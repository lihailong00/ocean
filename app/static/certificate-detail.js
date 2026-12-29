import { onMounted, ref } from "vue";
import { getCertificate, revokeCertificate } from "./api.js";

export const CertificateDetail = {
  props: { actor: { type: String, required: true }, id: { type: Number, required: true } },
  emits: ["close", "changed"],
  setup(props, { emit }) {
    const dialog = ref(null);
    const certificate = ref(null);
    const error = ref("");
    const confirming = ref(false);
    const revoking = ref(false);

    async function load() {
      error.value = "";
      try {
        certificate.value = await getCertificate(props.actor, props.id);
      } catch (e) {
        error.value = e.message;
      }
    }
    async function revoke() {
      revoking.value = true;
      error.value = "";
      try {
        certificate.value = await revokeCertificate(props.actor, props.id);
        confirming.value = false;
        emit("changed");
      } catch (e) {
        error.value = `The certificate was not confirmed as revoked. ${e.message}`;
      } finally {
        revoking.value = false;
      }
    }
    onMounted(() => {
      dialog.value.showModal(); // native modal: focus trap and Escape to close
      load();
    });
    return { dialog, certificate, error, confirming, revoking, load, revoke };
  },
  template: `
    <dialog ref="dialog" aria-labelledby="detail-title" @close="$emit('close')">
      <header>
        <h2 id="detail-title">Certificate</h2>
        <button @click="dialog.close()">Close</button>
      </header>
      <div v-if="error" class="notice error" role="alert">
        <p>{{ error }}</p><button v-if="!certificate" @click="load">Try again</button>
      </div>
      <p v-else-if="!certificate" class="notice" role="status">Loading certificate…</p>
      <template v-if="certificate">
        <dl>
          <dt>Serial number</dt><dd class="mono">{{ certificate.serial_number }}</dd>
          <dt>Learner</dt><dd>{{ certificate.learner_name }}</dd>
          <dt>Course</dt><dd>{{ certificate.course_title }}</dd>
          <dt>Issued</dt><dd>{{ certificate.issued_at_local }} ({{ certificate.timezone }})</dd>
          <dt>Status</dt>
          <dd><span class="tag" :class="certificate.status">{{ certificate.status }}</span></dd>
        </dl>
        <h3>Audit history</h3>
        <ol class="audit">
          <li v-for="event in certificate.audit_events" :key="event.action">
            <strong>{{ event.action }}</strong> {{ event.created_at_local }} by {{ event.actor }}
          </li>
        </ol>
        <div v-if="certificate.status === 'active'" class="revoke">
          <button v-if="!confirming" class="danger" @click="confirming = true">Revoke…</button>
          <div v-else role="group" aria-label="Confirm revocation">
            <p>Revoke {{ certificate.learner_name }}’s certificate for
              {{ certificate.course_title }}? This cannot be undone, and bulk issue will not
              replace it.</p>
            <button :disabled="revoking" @click="confirming = false">Keep certificate</button>
            <button class="danger" :disabled="revoking" @click="revoke">
              {{ revoking ? "Revoking…" : "Revoke certificate" }}
            </button>
          </div>
        </div>
      </template>
    </dialog>`,
};
