<script setup lang="ts">
// Residents of the property in the switcher (FR-47). The office adds a resident with name, email, phone and unit;
// the resident confirms by the email link, then presses "Share my phone number" in Telegram and the bot links them to
// their unit and property. Moving out ends their bot access; their tickets stay with the unit.
definePageMeta({ roles: ['staff', 'admin'] })

interface Resident {
  id: number, unit_no: string, full_name: string, email: string, phone: string, occupant: 'owner' | 'tenant'
  status: 'email_sent' | 'confirmed' | 'connected' | 'moved_out', created_at: string
}
const STATUS: Record<Resident['status'], string> = {
  email_sent: 'Email sent – not confirmed', confirmed: 'Confirmed – Telegram not linked yet', connected: 'Telegram linked', moved_out: 'Moved out',
}

const api = useApi()
const property = useProperty()
const rows = ref<Resident[]>([])
const codeOnly = ref(0)
const botLink = ref<string | null>(null)
const error = ref('')
const message = ref('')
const busy = ref(false)
const showAdd = ref(false)
const { user: me } = useAuth()
const canEdit = computed(() => me.value?.role === 'admin') // only the property's JMB admin adds or moves out residents
const search = ref('')
const blank = () => ({ unit_no: '', full_name: '', email: '', phone: '', occupant: 'owner' })
const form = reactive(blank())
const shown = computed(() => {
  const q = search.value.trim().toLowerCase()
  return q ? rows.value.filter(r => `${r.unit_no} ${r.full_name} ${r.email} ${r.phone}`.toLowerCase().includes(q)) : rows.value
})

async function load() {
  try {
    const data = await api<{ items: Resident[], code_only: number, bot_link: string | null }>('/residents')
    rows.value = data.items
    codeOnly.value = data.code_only
    botLink.value = data.bot_link
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the residents.')
  }
}
onMounted(load)
watch(() => property.state.value.current?.id, load)

async function run(work: () => Promise<unknown>, done: (r: any) => string) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    message.value = done(await work())
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please check and try again.')
  } finally {
    busy.value = false
  }
}
const add = () => run(() => api('/residents', { method: 'POST', body: { ...form } }), (r: Resident & { emailed: boolean }) => {
  Object.assign(form, blank())
  showAdd.value = false
  return r.emailed
    ? `${r.full_name} (${r.unit_no}) added. The confirmation email is on its way.`
    : `${r.full_name} added, but this address cannot receive mail here. Correct it and add again.`
})
const resend = (r: Resident) => run(() => api(`/residents/${r.id}/resend`, { method: 'POST' }), () => `New link sent to ${r.email}.`)
function moveOut(r: Resident) {
  if (!window.confirm(`${r.full_name} moved out of ${r.unit_no}? The bot stops answering them; their tickets stay with the unit.`)) return
  run(() => api(`/residents/${r.id}/move-out`, { method: 'POST' }), () => `${r.full_name} moved out of ${r.unit_no}.`)
}
</script>

<template>
  <section class="residents">
    <div class="page-head">
      <div>
        <h1>Residents</h1>
        <p class="hint">
          Add a resident here: they get an email to confirm their details, then press "Share my phone number" in the HuniOne
          bot<template v-if="botLink"> (<a :href="botLink" target="_blank" rel="noopener">{{ botLink }}</a>)</template>.
          The bot knows them by that number and works only for their unit.
        </p>
      </div>
      <button v-if="canEdit" type="button" :aria-expanded="showAdd" @click="showAdd = !showAdd"><FlowIcon :name="showAdd ? 'x' : 'plus'" />{{ showAdd ? 'Cancel' : 'Add resident' }}</button>
    </div>
    <p v-if="!canEdit" class="card notice">Read only: residents are added and moved out by the JMB admin of this
      property.</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <form v-if="showAdd && canEdit" class="card add" @submit.prevent="add">
      <label>Unit <input v-model="form.unit_no" required maxlength="20" placeholder="A-12-03"></label>
      <label>Full name <input v-model="form.full_name" required minlength="2" maxlength="100"></label>
      <label>Email <input v-model="form.email" type="email" required maxlength="255"></label>
      <label>Phone (Telegram number) <input v-model="form.phone" required maxlength="25" placeholder="012-345 6789"></label>
      <label>Living as <select v-model="form.occupant"><option value="owner">Owner</option><option value="tenant">Tenant</option></select></label>
      <button type="submit" :disabled="busy">Save and send email</button>
    </form>

    <div class="tools">
      <input v-model="search" type="search" placeholder="Search unit, name, email or phone" aria-label="Search residents">
      <span class="hint">{{ rows.filter(r => r.status === 'connected').length }} linked · {{ rows.filter(r => r.status !== 'connected' && r.status !== 'moved_out').length }} waiting<template v-if="codeOnly"> · {{ codeOnly }} registered earlier with a unit code</template></span>
    </div>

    <div class="paper">
      <table>
        <thead><tr><th>Unit</th><th>Name</th><th>Contact</th><th>Status</th><th /></tr></thead>
        <tbody>
          <tr v-for="r in shown" :key="r.id" :class="{ gone: r.status === 'moved_out' }">
            <td data-label="Unit"><strong>{{ r.unit_no }}</strong><br><span class="hint">{{ r.occupant === 'owner' ? 'Owner' : 'Tenant' }}</span></td>
            <td data-label="Name">{{ r.full_name }}</td>
            <td data-label="Contact">{{ r.phone }}<br><span class="hint">{{ r.email }}</span></td>
            <td data-label="Status"><span class="chip" :class="{ ok: r.status === 'connected' }">{{ STATUS[r.status] }}</span></td>
            <td class="actions">
              <button v-if="canEdit && r.status === 'email_sent'" type="button" class="secondary" :disabled="busy" @click="resend(r)">Resend email</button>
              <button v-if="canEdit && r.status !== 'moved_out'" type="button" class="secondary" :disabled="busy" @click="moveOut(r)">Moved out</button>
            </td>
          </tr>
          <tr v-if="!shown.length"><td colspan="5" class="hint">No residents yet. Add one above.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.residents { display: grid; gap: var(--gap); }
.add { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; align-items: end; }
.add label { display: grid; gap: 4px; font-size: 14px; }
.tools { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.tools input { min-width: 280px; }
.actions { display: flex; gap: 6px; justify-content: end; flex-wrap: wrap; }
.chip.ok { background: #e3f6ea; color: #136c35; }
tr.gone td { color: var(--muted); }
.notice { padding: 10px 14px; }
</style>
