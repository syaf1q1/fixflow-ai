<script setup lang="ts">
// Opened from the resident's email (FR-47): shows the details the office saved and confirms them. Then the resident
// opens the HuniOne bot and presses "Share my phone number". No login: the one-time link is the key.
definePageMeta({ public: true })

interface Details { full_name: string, unit_no: string, property: string, phone: string, occupant: string, confirmed: boolean, bot_link: string | null }
const route = useRoute()
const api = useApi()
const token = computed(() => (typeof route.query.token === 'string' ? route.query.token : ''))
const details = ref<Details | null>(null)
const error = ref('')
const busy = ref(false)

onMounted(async () => {
  if (!token.value) return
  try {
    details.value = await api<Details>('/residents/verify/details', { method: 'POST', body: { token: token.value } })
  } catch (e) {
    error.value = errorMessage(e, 'This link does not work any more. Ask the management office for a new one.')
  }
})
async function confirm() {
  busy.value = true
  error.value = ''
  try {
    await api('/residents/verify', { method: 'POST', body: { token: token.value } })
    if (details.value) details.value.confirmed = true
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Try the link again.')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="auth-content">
    <p class="eyebrow">Resident registration</p>
    <h1>Confirm your details</h1>
    <p v-if="!token" class="error" role="alert">This link is incomplete. Open the full link from the email.</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <template v-if="details">
      <dl class="facts">
        <dt>Name</dt><dd>{{ details.full_name }}</dd>
        <dt>Unit</dt><dd>{{ details.unit_no }} ({{ details.occupant === 'owner' ? 'owner' : 'tenant' }})</dd>
        <dt>Property</dt><dd>{{ details.property }}</dd>
        <dt>Phone</dt><dd>{{ details.phone }}</dd>
      </dl>
      <template v-if="details.confirmed">
        <p class="ok" role="status">Confirmed. Last step: open HuniOne on Telegram from this phone and press "Share my phone number".</p>
        <a v-if="details.bot_link" :href="details.bot_link" class="button" target="_blank" rel="noopener">Open HuniOne on Telegram</a>
      </template>
      <template v-else>
        <p class="hint">Is everything correct? If not, do not confirm – call the management office to change it.</p>
        <button type="button" :disabled="busy" @click="confirm">Yes, these are my details</button>
      </template>
    </template>
  </section>
</template>

<style scoped>
.facts { display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; margin: 8px 0 16px; }
.facts dt { color: var(--muted); }
.facts dd { margin: 0; font-weight: 500; }
</style>
