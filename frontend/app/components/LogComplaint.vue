<script setup lang="ts">
const api = useApi()
const { state } = useProperty()
// "Log a complaint": for complaints that come by phone, at the counter or from the guardhouse
// (no signal in a lift, no internet, the bot is down). Same AI and code rules; no Telegram messages.
interface Logged { id: number, ticket: string, emergency: boolean }
const logDialog = ref<HTMLDialogElement>()
const logForm = reactive({ source: 'phone', unit: '', text: '' })
const logError = ref('')
const logging = ref(false)

async function logComplaint() {
  logging.value = true
  logError.value = ''
  try {
    const result = await api<Logged>('/complaints', {
      method: 'POST',
      body: { source: logForm.source, unit: logForm.unit.trim() || null, text: logForm.text },
    })
    if (result.emergency) {
      window.alert(`${result.ticket} looks like an EMERGENCY.\nCall the guardhouse and the lift or emergency services now. `
        + 'HuniOne only records it.')
    }
    Object.assign(logForm, { source: 'phone', unit: '', text: '' })
    logDialog.value?.close()
    await navigateTo(`/complaints/${result.id}`)
  } catch (e) {
    logError.value = errorMessage(e, 'Could not save it. Check the unit number (like A-12-03) and try again.')
  } finally {
    logging.value = false
  }
}

const route = useRoute()
watch(() => route.path, () => logDialog.value?.close())
</script>

<template>
  <button class="add" aria-label="Log complaint" @click="logDialog?.showModal()"><FlowIcon name="plus" /><span>Log complaint</span></button>
  <dialog ref="logDialog" aria-labelledby="log-title" @cancel="logging && $event.preventDefault()">
    <div class="page-head">
      <h2 id="log-title">Log complaint</h2>
      <button class="icon-button" :disabled="logging" aria-label="Close" @click="logDialog?.close()"><FlowIcon name="x" /></button>
    </div>
    <form class="form" @submit.prevent="logComplaint">
      <p v-if="state.current" class="property-name"><FlowIcon name="building" /> {{ state.current.name }}</p>
      <p class="hint">For reports outside Telegram, call the person back with updates. HuniOne will sort the complaint as usual.</p>
      <label>Source
        <select v-model="logForm.source">
          <option value="phone">Phone call</option><option value="walk_in">At the counter</option><option value="guardhouse">Guardhouse</option>
        </select>
      </label>
      <label>Unit (leave blank for a common area)
        <input v-model="logForm.unit" maxlength="10" placeholder="A-12-03" aria-label="Unit">
      </label>
      <label>Complaint
        <textarea v-model="logForm.text" rows="4" maxlength="2000" required placeholder="Use the caller’s words. Leave out names and phone numbers." />
      </label>
      <p class="hint"><strong>If anyone is in danger or trapped in a lift, call the guardhouse and emergency services first.</strong></p>
      <p v-if="logError" class="error" role="alert">{{ logError }}</p>
      <div class="buttons">
        <button type="button" class="secondary" :disabled="logging" @click="logDialog?.close()">Cancel</button>
        <button type="submit" :disabled="logging || !logForm.text.trim()">{{ logging ? 'Saving…' : 'Save ticket' }}</button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.buttons { justify-content: end; }
.property-name { color: var(--accent); font-weight: 500; }
@media (max-width: 680px) {
  .add { width: 40px; padding: 0; }
  .add span { display: none; }
}
</style>
