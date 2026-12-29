import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { downloadCsv, getCertificates } from "./api.js";
import { CertificateDetail } from "./certificate-detail.js";

const COLUMNS = [
  { key: "learner_name", label: "Learner" },
  { key: "course_title", label: "Course" },
  { key: "serial_number", label: "Serial number" },
  { key: "issue_date", label: "Issued" },
  { key: "status", label: "Status" },
];

export const CertificateList = {
  components: { CertificateDetail },
  props: { actor: { type: String, required: true } },
  setup(props) {
    const query = reactive({ search: "", sort: "issue_date", order: "desc", page: 1, page_size: 10 });
    const typed = ref("");
    const result = ref(null);
    const loading = ref(false);
    const error = ref("");
    const exporting = ref(false);
    const exportError = ref("");
    const openId = ref(null);
    let pending; // aborted when a newer request starts, so old answers never win
    let debounce;

    async function load() {
      pending?.abort();
      const current = (pending = new AbortController());
      loading.value = true;
      error.value = "";
      try {
        const data = await getCertificates(props.actor, { ...query }, current.signal);
        if (current !== pending) return;
        result.value = data;
        loading.value = false;
      } catch (e) {
        if (current !== pending || e.name === "AbortError") return;
        error.value = e.message;
        loading.value = false;
      }
    }

    function applySearch() {
      clearTimeout(debounce);
      if (query.search === typed.value.trim()) return;
      query.search = typed.value.trim();
      query.page = 1;
    }
    watch(typed, () => {
      clearTimeout(debounce);
      debounce = setTimeout(applySearch, 300);
    });
    watch(query, load);
    onMounted(load);
    onUnmounted(() => {
      clearTimeout(debounce);
      pending?.abort();
    });

    function sortBy(key) {
      const flip = query.sort === key && query.order === "asc";
      Object.assign(query, { sort: key, order: flip ? "desc" : "asc", page: 1 });
    }
    const ariaSort = (key) =>
      query.sort !== key ? "none" : query.order === "asc" ? "ascending" : "descending";

    async function exportCsv() {
      applySearch(); // export what is typed, even inside the debounce window
      exporting.value = true;
      exportError.value = "";
      try {
        const { search, sort, order } = query;
        await downloadCsv(props.actor, { search, sort, order });
      } catch (e) {
        exportError.value = e.message;
      } finally {
        exporting.value = false;
      }
    }

    const pages = computed(() => Math.max(1, Math.ceil((result.value?.total ?? 0) / query.page_size)));
    const range = computed(() => {
      const { total = 0, items = [], page = 1, page_size = 10 } = result.value ?? {};
      const first = (page - 1) * page_size + 1;
      const n = (value) => value.toLocaleString("en-AU");
      return items.length ? `${n(first)}–${n(first + items.length - 1)} of ${n(total)}` : "";
    });
    return {
      COLUMNS, query, typed, result, loading, error, exporting, exportError, openId,
      load, applySearch, sortBy, ariaSort, exportCsv, pages, range,
    };
  },
  template: `
    <section>
      <form class="toolbar" @submit.prevent="applySearch">
        <input v-model="typed" type="search" maxlength="200" aria-label="Search certificates"
               placeholder="Search learner or serial number">
        <button type="button" :disabled="exporting || !result?.total" @click="exportCsv">
          {{ exporting ? "Exporting…" : "Export CSV" }}
        </button>
      </form>
      <p v-if="exportError" class="notice error" role="alert">{{ exportError }}</p>

      <div v-if="error" class="notice error" role="alert">
        <p>Certificates could not be loaded. {{ error }}</p>
        <button @click="load">Try again</button>
      </div>
      <p v-else-if="!result" class="notice" role="status">Loading certificates…</p>
      <div v-else :class="{ stale: loading }" :aria-busy="loading">
        <p v-if="!result.items.length" class="notice" role="status">
          <template v-if="result.total">This page is empty now.
            <button class="link" @click="query.page = 1">Go to the first page</button></template>
          <template v-else-if="query.search">No certificates match “{{ query.search }}”.
            <button class="link" @click="typed = ''; applySearch()">Clear search</button></template>
          <template v-else>No certificates yet. Use Bulk issue to create the first ones.</template>
        </p>
        <template v-else>
          <div class="scroll">
            <table>
              <thead><tr>
                <th v-for="c in COLUMNS" :key="c.key" :aria-sort="ariaSort(c.key)">
                  <button class="sort" @click="sortBy(c.key)">{{ c.label }}
                    <span aria-hidden="true">{{ query.sort !== c.key ? "" : query.order === "asc" ? "▲" : "▼" }}</span>
                  </button>
                </th>
              </tr></thead>
              <tbody>
                <tr v-for="c in result.items" :key="c.id">
                  <td><button class="link" @click="openId = c.id">{{ c.learner_name }}</button></td>
                  <td>{{ c.course_title }}</td>
                  <td class="mono">{{ c.serial_number }}</td>
                  <td class="nowrap">{{ c.issued_at_local }}</td>
                  <td><span class="tag" :class="c.status">{{ c.status }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="pager">
            <span role="status">{{ loading ? "Loading…" : range }}</span>
            <label>Rows
              <select v-model.number="query.page_size" @change="query.page = 1">
                <option v-for="n in [10, 25, 50, 100]" :key="n">{{ n }}</option>
              </select>
            </label>
            <button :disabled="query.page <= 1" @click="query.page--">Previous</button>
            <span>Page {{ query.page }} of {{ pages.toLocaleString("en-AU") }}</span>
            <button :disabled="query.page >= pages" @click="query.page++">Next</button>
          </div>
        </template>
      </div>
      <certificate-detail v-if="openId" :key="openId" :id="openId" :actor="actor"
                          @close="openId = null" @changed="load" />
    </section>`,
};
