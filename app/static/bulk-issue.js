import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { bulkIssue, getCompletions, getCourses, newKey } from "./api.js";

export const BulkIssue = {
  props: { actor: { type: String, required: true } },
  emits: ["busy"],
  setup(props, { emit }) {
    const courses = ref(null);
    const courseId = ref(null);
    const completions = ref(null);
    const loadError = ref("");
    const submitting = ref(false);
    const submitError = ref(null);
    const operation = ref(null);
    const course = computed(() => courses.value?.find((c) => c.id === courseId.value));
    // The key names one intended operation. It survives an uncertain failure, so
    // "Try again" cannot issue twice.
    let key = null;
    let pending;

    async function loadCourses() {
      loadError.value = "";
      try {
        courses.value = await getCourses(props.actor);
        courseId.value ??= courses.value[0]?.id ?? null;
      } catch (e) {
        loadError.value = e.message;
      }
    }
    async function loadCompletions() {
      pending?.abort();
      const current = (pending = new AbortController());
      loadError.value = "";
      try {
        const data = await getCompletions(props.actor, courseId.value, current.signal);
        if (current === pending) completions.value = data;
      } catch (e) {
        if (current === pending && e.name !== "AbortError") loadError.value = e.message;
      }
    }
    async function reload() {
      await loadCourses();
      if (courseId.value) await loadCompletions();
    }
    watch(courseId, () => {
      key = null;
      completions.value = operation.value = submitError.value = null;
      loadCompletions();
    });
    onMounted(loadCourses);
    onUnmounted(() => pending?.abort());

    async function submit() {
      if (submitting.value) return; // a second click before the button is redrawn
      submitting.value = true;
      emit("busy", true);
      submitError.value = operation.value = null;
      key ??= newKey();
      try {
        operation.value = await bulkIssue(props.actor, courseId.value, key);
        key = null;
      } catch (e) {
        const refused = e.status >= 400 && e.status < 500;
        if (refused) key = null;
        submitError.value = { message: e.message, refused };
      } finally {
        submitting.value = false;
        emit("busy", false);
      }
      if (operation.value) await reload();
    }
    return {
      courses, courseId, course, completions, loadError, submitting, submitError, operation,
      reload, submit,
    };
  },
  template: `
    <section>
      <div v-if="loadError" class="notice error" role="alert">
        <p>Course data could not be loaded. {{ loadError }}</p>
        <button @click="reload">Try again</button>
      </div>
      <p v-if="!courses && !loadError" class="notice" role="status">Loading courses…</p>
      <p v-else-if="courses && !courses.length" class="notice">This tenant has no courses.</p>
      <template v-else-if="course">
        <div class="toolbar">
          <label>Course
            <select v-model="courseId" :disabled="submitting">
              <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.title }}</option>
            </select>
          </label>
          <button class="primary" :disabled="submitting || (!course.eligible && !submitError)" @click="submit">
            {{ submitting ? "Issuing…" : submitError && !submitError.refused ? "Try again"
               : !course.eligible ? "No eligible learners"
               : course.eligible === 1 ? "Issue 1 certificate"
               : "Issue " + course.eligible.toLocaleString("en-AU") + " certificates" }}
          </button>
        </div>
        <p class="summary">
          {{ course.enrolled }} enrolled, {{ course.completed }} completed,
          {{ course.certified }} certified, {{ course.revoked }} revoked, <strong>{{ course.eligible }} eligible</strong>.
        </p>

        <div aria-live="polite">
          <p v-if="submitting" class="notice">Operation in progress. Issuing certificates…</p>
          <div v-else-if="submitError" class="notice error" role="alert">
            <p>{{ submitError.message }}</p>
            <p v-if="!submitError.refused">The operation may still have finished. It is safe to
              try again: no learner can receive a second certificate.</p>
          </div>
          <div v-else-if="operation" class="notice done">
            <p><strong>Operation {{ operation.status }}:</strong>
              {{ operation.summary.issued }} issued, {{ operation.summary.skipped }} skipped,
              {{ operation.summary.failed }} failed.</p>
            <p class="mono">{{ operation.operation_id }}</p>
          </div>
        </div>

        <div v-if="operation" class="scroll">
          <table>
            <caption>Outcome for each learner</caption>
            <thead><tr><th>Learner</th><th>Outcome</th><th>Detail</th></tr></thead>
            <tbody>
              <tr v-for="r in operation.results" :key="r.learner_id">
                <td>{{ r.learner_name }}</td>
                <td><span class="tag" :class="r.outcome">{{ r.outcome }}</span></td>
                <td :class="{ mono: r.serial_number }">{{ r.serial_number ?? r.message }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="completions" class="scroll">
          <table>
            <caption>Course completions</caption>
            <thead><tr><th>Learner</th><th>Completed on</th><th>Certificate</th></tr></thead>
            <tbody>
              <tr v-for="(e, i) in completions.items" :key="i">
                <td>{{ e.learner_name }}</td>
                <td>{{ e.completed_on ?? "Not completed" }}</td>
                <td>
                  <span v-if="e.certificate_status" class="tag" :class="e.certificate_status">{{ e.certificate_status }}</span>
                  <template v-else>{{ e.completed_on ? "Eligible" : "None" }}</template>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-if="completions.truncated" class="summary">Showing the first {{ completions.items.length }}
            learners. Bulk issue includes all of them.</p>
        </div>
        <p v-else-if="!loadError" class="notice" role="status">Loading completions…</p>
      </template>
    </section>`,
};
