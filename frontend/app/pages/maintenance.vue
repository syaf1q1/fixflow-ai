<script setup lang="ts">
// Staff and admin: scheduled preventive maintenance (FR-39, improvement guide item 8). Each asset has a contractor,
// a checklist and an interval. On its date the backend makes a ticket with a job for the contractor, so the normal
// flow is reused: Accept job -> Start work -> Mark as done -> staff check and close. Design: backend/app/maintenance.py.
definePageMeta({ roles: ['staff', 'admin'] })

interface Asset {
  id: number, name: string, location: string, block: string | null, category: string, category_label: string
  checklist: string, interval_days: number, next_due: string, active: boolean, company: string, company_id: number
  visits: number, last_due: string | null, last_status: string | null
}
interface Visit {
  due_date: string, id: number, ticket: string, status: string, job_status: string | null, company: string | null
  closed_at: string | null, service_note: string | null, has_photo: boolean, late: boolean, missed: boolean
}
interface History { id: number, name: string, location: string, next_due: string, visits: Visit[] }
interface Company { id: number, name: string, trade: string }

const CATEGORIES: Record<string, string> = {
  pool: 'Swimming pool', gym: 'Gym equipment', lift: 'Lift', landscaping: 'Landscaping',
  cleaning: 'Common-area cleaning', water_tank: 'Water tank', electrical: 'Electrical', other: 'Other',
}
const EXAMPLES = [
  { name: 'Swimming pool maintenance', category: 'pool', interval_days: 7, location: 'Level 5 pool deck', checklist: 'Test pH and chlorine\nClean skimmer baskets\nBackwash the filter' },
  { name: 'Gym equipment inspection', category: 'gym', interval_days: 30, location: 'Block A, level 5 gym', checklist: 'Check treadmill belts\nTighten loose bolts\nWipe and disinfect' },
  { name: 'Lift servicing', category: 'lift', interval_days: 30, location: 'Block A lifts 1–2', checklist: 'Inspect doors and sensors\nTest the alarm and intercom\nLubricate the guide rails' },
  { name: 'Landscaping and tree care', category: 'landscaping', interval_days: 14, location: 'Garden and car park', checklist: 'Cut the grass\nTrim trees near walkways\nClear the drains' },
]

const { areaLabel, areaCodes } = usePropertyAreas()
const api = useApi()
const assets = ref<Asset[]>([])
const companies = ref<Company[]>([])
const history = ref<History | null>(null)
const error = ref('')
const message = ref('')
const busy = ref(false)
const showForm = ref(false)
const today = new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 10) // Malaysia date
const form = reactive({ name: '', location: '', block: '', category: 'pool', company_id: 0, checklist: '', interval_days: 7, next_due: today })

async function load() {
  try {
    ;[assets.value, companies.value] = await Promise.all([
      api<Asset[]>('/maintenance/assets'), api<Company[]>('/maintenance/companies')])
    if (!form.company_id) form.company_id = companies.value[0]?.id ?? 0
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the maintenance schedule.')
  }
}
onMounted(load)

function useExample(example: typeof EXAMPLES[number]) {
  Object.assign(form, example)
}

async function run<T>(work: () => Promise<T>, done: (result: T) => string) {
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
const addAsset = () => run(() => api('/maintenance/assets', { method: 'POST', body: { ...form, block: form.block || null } }), () => {
  showForm.value = false
  return `${form.name} added. The first visit is made on ${form.next_due}.`
})
const runNow = () => run(() => api<{ visits_made: number }>('/maintenance/run', { method: 'POST' }),
  r => r.visits_made ? `${r.visits_made} visit${r.visits_made > 1 ? 's' : ''} made. The contractors were emailed.` : 'No visits are due today.')
const toggle = (asset: Asset) => run(() => api(`/maintenance/assets/${asset.id}/active`, { method: 'POST', body: { active: !asset.active } }),
  () => `${asset.name} ${asset.active ? 'paused' : 'restarted'}.`)
async function showHistory(asset: Asset) {
  try {
    history.value = await api<History>(`/maintenance/assets/${asset.id}/history`)
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the service history.')
  }
}
const day = (value: string) => new Date(`${value}T00:00:00+08:00`).toLocaleDateString('en-MY', { day: 'numeric', month: 'short', year: 'numeric' })
</script>

<template>
  <section class="maintenance">
    <div class="page-head">
      <div>
        <h1>Scheduled maintenance</h1>
        <p class="hint">Regular services by the JMB panel contractors. Each visit becomes a job in their "My jobs" list on its date.</p>
      </div>
      <div class="buttons">
        <button type="button" class="secondary" :disabled="busy" @click="runNow"><FlowIcon name="calendar" />Make today's visits now</button>
        <button type="button" :aria-expanded="showForm" @click="showForm = !showForm"><FlowIcon name="plus" />Add asset</button>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <form v-if="showForm" class="card form" @submit.prevent="addAsset">
      <div class="examples">
        <span class="hint">Examples:</span>
        <button v-for="e in EXAMPLES" :key="e.name" type="button" class="secondary" @click="useExample(e)">{{ e.name }}</button>
      </div>
      <div class="fields">
        <label>What is serviced <input v-model="form.name" required maxlength="120"></label>
        <label>Where <input v-model="form.location" required maxlength="120"></label>
        <label>Category
          <select v-model="form.category"><option v-for="(label, key) in CATEGORIES" :key="key" :value="key">{{ label }}</option></select>
        </label>
        <label>{{ areaLabel }} <select v-model="form.block"><option value="">All / shared</option><option v-for="code in areaCodes" :key="code" :value="code">{{ areaLabel }} {{ code }}</option></select></label>
        <label>Contractor
          <select v-model="form.company_id" required><option v-for="c in companies" :key="c.id" :value="c.id">{{ c.name }} ({{ c.trade }})</option></select>
        </label>
        <label>Every (days) <input v-model.number="form.interval_days" type="number" min="1" max="366" required></label>
        <label>First visit <input v-model="form.next_due" type="date" :min="today" required></label>
      </div>
      <label>Checklist (one task per line) <textarea v-model="form.checklist" rows="4" maxlength="1500" required /></label>
      <div class="buttons"><button type="submit" :disabled="busy">Save asset</button></div>
    </form>

    <div class="paper">
      <p v-if="!assets.length" class="hint empty">No assets yet. Add the pool, lifts, gym and so on with "Add asset".</p>
      <table v-else>
        <thead><tr><th>Asset</th><th>Contractor</th><th>Every</th><th>Next visit</th><th>Last visit</th><th /></tr></thead>
        <tbody>
          <tr v-for="a in assets" :key="a.id" :class="{ paused: !a.active }">
            <td data-label="Asset"><strong>{{ a.name }}</strong><br><span class="hint">{{ a.category_label }} · {{ a.location }}</span></td>
            <td data-label="Contractor">{{ a.company }}</td>
            <td data-label="Every">{{ a.interval_days }} day{{ a.interval_days > 1 ? 's' : '' }}</td>
            <td data-label="Next visit">{{ a.active ? day(a.next_due) : 'Paused' }}</td>
            <td data-label="Last visit">
              <template v-if="a.last_due">{{ day(a.last_due) }} · {{ STATUS_LABELS[a.last_status ?? ''] ?? a.last_status }}</template>
              <template v-else>–</template>
            </td>
            <td class="actions">
              <button type="button" class="secondary" @click="showHistory(a)">History ({{ a.visits }})</button>
              <button type="button" class="secondary" :disabled="busy" @click="toggle(a)">{{ a.active ? 'Pause' : 'Restart' }}</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="history" class="paper">
      <div class="paper-head">
        <h2>{{ history.name }} – service history</h2>
        <span class="hint">{{ history.location }} · next visit {{ day(history.next_due) }}</span>
      </div>
      <p v-if="!history.visits.length" class="hint empty">No visits yet.</p>
      <table v-else>
        <thead><tr><th>Date</th><th>Ticket</th><th>Status</th><th>Service note</th></tr></thead>
        <tbody>
          <tr v-for="v in history.visits" :key="v.id">
            <td data-label="Date">{{ day(v.due_date) }}
              <span v-if="v.missed" class="chip u-emergency">Missed</span>
              <span v-else-if="v.late" class="chip u-high">Late</span>
            </td>
            <td data-label="Ticket"><NuxtLink :to="`/complaints/${v.id}`">{{ v.ticket }}</NuxtLink></td>
            <td data-label="Status">{{ STATUS_LABELS[v.status] ?? v.status }}<template v-if="v.closed_at"><br><span class="hint">{{ malaysiaTime(v.closed_at) }}</span></template></td>
            <td data-label="Service note">{{ v.service_note ?? '–' }}<template v-if="v.has_photo"> · photo on the ticket</template></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.maintenance { display: grid; gap: var(--gap); }
.examples { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px 14px; }
.fields label, .form > label { display: grid; gap: 4px; }
.actions { display: flex; gap: 6px; flex-wrap: wrap; justify-content: end; }
tr.paused td { color: var(--muted); }
</style>
