import { computed, createApp, onMounted, ref } from "vue";
import { getActors } from "./api.js";
import { BulkIssue } from "./bulk-issue.js";
import { CertificateList } from "./certificate-list.js";

const App = {
  components: { BulkIssue, CertificateList },
  setup() {
    const actors = ref([]);
    const email = ref("");
    const tab = ref("certificates");
    const busy = ref(false); // a bulk issue is running: stay on its page
    const error = ref("");
    const actor = computed(() => actors.value.find((a) => a.email === email.value));

    async function load() {
      error.value = "";
      try {
        actors.value = await getActors();
        email.value = actors.value[0]?.email ?? "";
      } catch (e) {
        error.value = e.message;
      }
    }
    onMounted(load);
    return { actors, email, actor, tab, busy, error, load };
  },
  template: `
    <header class="top">
      <h1>Certificate Admin Console</h1>
      <label class="actor">Acting as
        <select v-model="email" :disabled="busy">
          <option v-for="a in actors" :key="a.email" :value="a.email">{{ a.email }}</option>
        </select>
      </label>
      <p v-if="actor" class="tenant"><strong>{{ actor.tenant }}</strong> {{ actor.timezone }}</p>
    </header>
    <main>
      <div v-if="error" class="notice error" role="alert">
        <p>{{ error }}</p><button @click="load">Try again</button>
      </div>
      <template v-else-if="actor">
        <nav aria-label="Sections">
          <button :aria-current="tab === 'certificates' ? 'page' : null" :disabled="busy"
                  @click="tab = 'certificates'">Certificates</button>
          <button :aria-current="tab === 'issue' ? 'page' : null" :disabled="busy"
                  @click="tab = 'issue'">Bulk issue</button>
        </nav>
        <!-- The key rebuilds the page for a new actor, so no state crosses tenants. -->
        <certificate-list v-if="tab === 'certificates'" :key="email" :actor="email" />
        <bulk-issue v-else :key="email" :actor="email" @busy="busy = $event" />
      </template>
      <p v-else class="notice">Loading…</p>
    </main>`,
};

createApp(App).mount("#app");
