<script setup lang="ts">
// Staff ticket monitoring screen (FR-21, FR-21a). Design: docs/WORKFLOWS.md, section 3.
// The order comes from the server (backend/app/sla.py): emergencies, then overdue, then the soonest due time.
// Resident text is shown with {{ }} only (it escapes HTML). Never use v-html with resident text.
definePageMeta({ roles: ['staff', 'admin'] })

type Tab = 'active' | 'approval' | 'staff' | 'auto_replied' | 'closed'
const TABS: { value: Tab, label: string }[] = [
  { value: 'active', label: 'All open' },
  { value: 'approval', label: 'Needs approval' },
  { value: 'staff', label: 'Staff tickets' },
  { value: 'auto_replied', label: 'Auto-replied' },
  { value: 'closed', label: 'Closed' },
]
const REFRESH_SECONDS = 30

const api = useApi()
const tab = ref<Tab>('active')
const filters = reactive({ urgency: '', type: '', block: '', status: '', q: '' })
const rows = ref<TicketRow[]>([])
const summary = useState<Summary | null>('ticketSummary', () => null)
const error = ref('')
const loading = ref(false)
const updatedAt = ref<number | null>(null)
const now = ref(Date.now())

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
        + 'FixFlow only records it.')
    }
    Object.assign(logForm, { source: 'phone', unit: '', text: '' })
    await navigateTo(`/complaints/${result.id}`)
  } catch (e) {
    logError.value = errorMessage(e, 'Could not save it. Check the unit number (like A-12-03) and try again.')
  } finally {
    logging.value = false
  }
}

const metrics: { key: keyof Summary, label: string, icon: string }[] = [
  { key: 'open', label: 'Open tickets', icon: 'ticket' },
  { key: 'emergency', label: 'Emergency', icon: 'emergency' },
  { key: 'waiting_approval', label: 'Needs approval', icon: 'clipboard' },
  { key: 'overdue', label: 'Overdue', icon: 'clock' },
  { key: 'auto_replied_today', label: 'Auto-replied today', icon: 'spark' },
]
const types = ['plumbing', 'electrical', 'lift', 'security', 'cleanliness', 'facilities', 'noise', 'renovation', 'other']
const showFilters = ref(false)
const extra = ref<'overdue' | 'today' | ''>('')
const filterCount = computed(() => [filters.type, filters.urgency, filters.status, extra.value].filter(Boolean).length)
const hasFilters = computed(() => filterCount.value || filters.q || filters.block)
const day = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kuala_Lumpur' })
// The API returns up to 200 rows in SLA order. Only the two date shortcuts are local.
const results = computed(() => {
  if (extra.value === 'overdue') return rows.value.filter(row => row.overdue)
  if (extra.value === 'today') return rows.value.filter(row => day.format(new Date(row.created_at)) === day.format(now.value))
  return rows.value
})
const page = ref(1)
const pageSize = 5
const pages = computed(() => Math.max(1, Math.ceil(results.value.length / pageSize)))
const offset = computed(() => (page.value - 1) * pageSize)
const visibleRows = computed(() => results.value.slice(offset.value, offset.value + pageSize))
const pageNumbers = computed(() => {
  const start = Math.max(1, Math.min(page.value - 1, pages.value - 2))
  return Array.from({ length: Math.min(3, pages.value) }, (_, i) => start + i)
})

let searchTimer: ReturnType<typeof setTimeout>
let requestNumber = 0
async function load() {
  clearTimeout(searchTimer)
  const request = ++requestNumber
  loading.value = true
  try {
    const query: Record<string, string> = { tab: tab.value }
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) query[key] = value.trim()
    }
    const [tickets, totals] = await Promise.all([
      api<TicketRow[]>('/complaints', { query }),
      api<Summary>('/complaints/summary'),
    ])
    // An earlier search or scheduled refresh can finish after a newer filter change.
    if (request !== requestNumber) return
    rows.value = tickets
    summary.value = totals
    error.value = ''
    updatedAt.value = now.value = Date.now()
    page.value = Math.min(page.value, pages.value)
  } catch (e) {
    if (request === requestNumber) error.value = errorMessage(e, 'Could not load the tickets. Please try again.')
  } finally {
    if (request === requestNumber) loading.value = false
  }
}

function search() {
  page.value = 1
  load()
}

function queueSearch() {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(search, 350)
}

function resetFilters() {
  Object.assign(filters, { urgency: '', type: '', block: '', status: '', q: '' })
  extra.value = ''
}

function showTab(value: Tab) {
  tab.value = value
  filters.urgency = ''
  if (filters.status === 'waiting_approval' && value !== 'approval') filters.status = ''
  extra.value = ''
  search()
}

function shortcut(key: keyof Summary) {
  resetFilters()
  tab.value = key === 'auto_replied_today' ? 'auto_replied' : key === 'waiting_approval' ? 'approval' : 'active'
  if (key === 'emergency') filters.urgency = 'emergency'
  if (key === 'waiting_approval') filters.status = 'waiting_approval'
  if (key === 'overdue') extra.value = 'overdue'
  if (key === 'auto_replied_today') extra.value = 'today'
  showFilters.value = false
  search()
}

let timer: ReturnType<typeof setInterval>
onMounted(() => {
  load()
  timer = setInterval(load, REFRESH_SECONDS * 1000)
})
onBeforeUnmount(() => {
  requestNumber++
  clearInterval(timer)
  clearTimeout(searchTimer)
})
</script>

<template>
  <section>
    <div class="paper metrics" aria-label="Ticket summary">
      <button v-for="metric in metrics" :key="metric.key" :class="'tone-' + metric.key" @click="shortcut(metric.key)">
        <span class="symbol"><FlowIcon :name="metric.icon" /></span>
        <span><strong>{{ summary?.[metric.key] ?? '–' }}</strong>{{ metric.label }}</span>
      </button>
    </div>

    <div class="paper queue">
      <div class="paper-head">
        <h1>Ticket queue</h1>
        <form class="input-icon" role="search" @submit.prevent="search">
          <input v-model="filters.q" type="search" maxlength="100" placeholder="Search tickets" aria-label="Search by ticket or words" @input="queueSearch">
          <button class="icon-button" aria-label="Search"><FlowIcon name="search" /></button>
        </form>
        <button class="secondary filter-button" :aria-expanded="showFilters" aria-controls="ticket-filters" @click="showFilters = !showFilters">
          <FlowIcon name="filter" />Filters{{ filterCount ? ' (' + filterCount + ')' : '' }}
        </button>
        <button class="add" @click="logDialog?.showModal()"><FlowIcon name="plus" />Log complaint</button>
      </div>

      <nav class="tabs" aria-label="Ticket lists">
        <button v-for="item in TABS" :key="item.value" :class="{ active: tab === item.value }"
                :aria-pressed="tab === item.value" @click="showTab(item.value)">
          {{ item.label }}
          <span v-if="summary && item.value === 'active'" class="count">{{ summary.open }}</span>
          <span v-if="summary && item.value === 'approval'" class="count" title="Waiting for a decision">{{ summary.waiting_approval }}</span>
        </button>
        <label class="block-filter">
          <FlowIcon name="building" />
          <select v-model="filters.block" aria-label="Block" @change="search">
            <option value="">All blocks</option><option value="A">Block A</option><option value="B">Block B</option>
          </select>
        </label>
      </nav>
      <div v-show="showFilters" id="ticket-filters" class="filters">
        <label class="field">Urgency
          <select v-model="filters.urgency" @change="search">
            <option value="">Any urgency</option><option value="emergency">Emergency</option>
            <option value="high">High</option><option value="normal">Normal</option><option value="low">Low</option>
          </select>
        </label>
        <label class="field">Type
          <select v-model="filters.type" @change="search">
            <option value="">Any type</option>
            <option v-for="type in types" :key="type" :value="type">{{ type.charAt(0).toUpperCase() + type.slice(1) }}</option>
          </select>
        </label>
        <label class="field">Status
          <select v-model="filters.status" @change="search">
            <option value="">Any status</option>
            <option v-for="(label, value) in STATUS_LABELS" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <button class="secondary" @click="resetFilters(); search()">Clear filters</button>
      </div>
      <div v-if="extra || (!showFilters && hasFilters)" class="applied">
        <span v-if="extra">{{ extra === 'overdue' ? 'Overdue' : 'Received today' }}</span>
        <template v-if="!showFilters">
          <span v-if="filters.urgency" class="capitalize">{{ filters.urgency }}</span>
          <span v-if="filters.type" class="capitalize">{{ filters.type }}</span>
          <span v-if="filters.status">{{ STATUS_LABELS[filters.status] }}</span>
        </template>
        <button class="secondary" @click="resetFilters(); search()"><FlowIcon name="x" />Clear filters</button>
      </div>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <table v-if="visibleRows.length" aria-label="Complaints" :aria-busy="loading">
        <thead>
          <tr><th>Issue</th><th>Location</th><th>Urgency</th><th>Status</th><th>Due in</th><th /></tr>
        </thead>
        <tbody>
          <tr v-for="row in visibleRows" :key="row.id"
              :class="{ emergency: row.urgency === 'emergency', late: row.overdue }">
            <td>
              <NuxtLink :to="'/complaints/' + row.id" class="issue">
                <span class="symbol"><FlowIcon :name="row.type === 'renovation' ? 'hammer' : row.type || 'ticket'" /></span>
                <span>
                  <strong>{{ row.preview || row.ticket }}</strong>
                  <span class="sub">
                    {{ row.ticket }} · {{ ageText(row.created_at, now) }} ago
                    <span v-if="row.reports > 1"><FlowIcon name="users" /> {{ row.reports }} reports</span>
                    <span v-if="row.has_photo" aria-label="Has photo" title="Has photo"><FlowIcon name="photo" /></span>
                  </span>
                  <span class="sub">
                    <span class="capitalize">{{ row.type ?? 'Not sorted' }}</span>
                    <span v-if="row.route">· {{ ROUTE_LABELS[row.route] ?? row.route }}</span>
                    <span v-if="row.source !== 'telegram'">· {{ SOURCE_LABELS[row.source] ?? row.source }}</span>
                  </span>
                </span>
              </NuxtLink>
            </td>
            <td class="location">
              {{ row.block ? 'Block ' + row.block : 'No unit' }}
              <span class="sub">{{ [row.unit, row.location && (LOCATION_LABELS[row.location] ?? row.location)].filter(Boolean).join(' · ') }}</span>
            </td>
            <td><UrgencyBadge :level="row.urgency" /></td>
            <td>
              <span class="state" :class="'s-' + row.status">{{ STATUS_LABELS[row.status] ?? row.status }}</span>
              <span v-if="row.company" class="sub">{{ row.company }}</span>
            </td>
            <td class="due" :class="{ overdue: row.overdue }" :title="malaysiaTime(row.due_at)">{{ dueText(row.due_at, row.overdue, now) }}</td>
            <td><FlowIcon name="right" /></td>
          </tr>
        </tbody>
      </table>
      <div v-else class="empty" role="status">
        <FlowIcon name="ticket" />
        <h2>{{ loading ? 'Loading tickets…' : error ? 'Tickets unavailable' : 'No tickets here' }}</h2>
        <button v-if="error" class="secondary" @click="load">Try again</button>
        <p v-else-if="!loading && hasFilters">Try another search or clear the filters.</p>
      </div>
      <footer class="page-head note">
        <div aria-live="polite">
          <span v-if="results.length">{{ offset + 1 }}–{{ offset + visibleRows.length }} of </span>{{ results.length }} tickets
          <span v-if="rows.length === 200"> · Latest 200 results</span>
        </div>
        <span class="refresh">Refreshes every {{ REFRESH_SECONDS }}s
          <template v-if="loading"> · Updating…</template>
          <template v-else-if="updatedAt"> · Updated {{ new Date(updatedAt).toLocaleTimeString('en-MY', { timeZone: 'Asia/Kuala_Lumpur' }) }}</template>
        </span>
        <nav v-if="pages > 1" class="buttons" aria-label="Ticket pages">
          <button class="secondary" :disabled="page <= 1" aria-label="Previous page" @click="page--"><FlowIcon name="left" /></button>
          <button v-for="n in pageNumbers" :key="n" :class="{ secondary: n !== page }" :aria-current="n === page ? 'page' : undefined" @click="page = n">{{ n }}</button>
          <button class="secondary" :disabled="page >= pages" aria-label="Next page" @click="page++"><FlowIcon name="right" /></button>
        </nav>
      </footer>
    </div>

    <dialog ref="logDialog" aria-labelledby="log-title" @cancel="logging && $event.preventDefault()">
      <div class="page-head">
        <h2 id="log-title">Log complaint</h2>
        <button class="icon-button" :disabled="logging" aria-label="Close" @click="logDialog?.close()"><FlowIcon name="x" /></button>
      </div>
      <form class="form" @submit.prevent="logComplaint">
        <p class="hint">For reports outside Telegram, call the person back with updates. FixFlow will sort the complaint as usual.</p>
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
  </section>
</template>

<style scoped>
.metrics { display: grid; grid-template-columns: 1fr .97fr 1.08fr .87fr 1.14fr; padding: 19px 0; }
.metrics button {
  gap: 12px; text-align: left; background: none; color: var(--muted); border: 0; border-radius: 0;
  justify-content: start; padding: 0 6px 0 min(2vw, 30px); font-size: 13px; font-weight: 450;
}
.metrics button + button { border-left: 1px solid var(--line); }
.metrics .symbol { --tone: inherit; }
.metrics button:first-child { --tone: var(--teal); }
.metrics strong { display: block; color: var(--ink); font-size: 28px; letter-spacing: -.03em; font-weight: 650; line-height: 1.2; margin-bottom: 3px; }
.metrics button:hover:not(:disabled) { background: none; }
.metrics button:hover strong { color: var(--tone); }
.metrics button:focus-visible { outline-offset: -3px; }
.paper-head { padding-bottom: 6px; }
.input-icon { width: clamp(170px,22vw,290px); }
.input-icon button { position: absolute; left: 1px; top: 50%; transform: translateY(-50%); background: transparent; }
.block-filter { display: flex; align-items: center; gap: 4px; margin-left: auto; color: var(--muted); }
.block-filter select { border: none; padding-inline: 4px; font-weight: 500; background: var(--panel); }
.filters, .applied { align-items: end; padding-block: 14px; border-bottom: 1px solid var(--line); }
.filters label { flex: 1 1 150px; }
.applied { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 14px; color: var(--teal); padding: 9px var(--space); }
.applied button { padding: 3px 9px; min-height: 32px; font-size: 13px; margin-left: auto; }
table { table-layout: fixed; }
th:first-child { width: 38%; }
th:nth-child(2) { width: 16%; }
th:nth-child(3) { width: 15%; }
th:nth-child(4) { width: 17%; }
th:nth-child(5) { width: 10%; }
td:last-child { color: var(--muted); padding-left: 0; }
tbody tr { position: relative; }
tbody tr:hover { background: var(--soft); }
.emergency { background: color-mix(in srgb, var(--red) 4%, var(--panel)); }
.emergency:hover { background: color-mix(in srgb, var(--red) 8%, var(--panel)); }
.late td:first-child { box-shadow: inset 3px 0 var(--red); }
.issue { display: flex; align-items: center; gap: 13px; color: var(--ink); text-decoration: none; }
.issue::after { content: ''; position: absolute; inset: 0; }
.issue strong { display: block; font-size: 14.5px; font-weight: 600; line-height: 1.35; }
.issue .symbol { color: var(--muted); background: var(--bg); width: 37px; height: 37px; }
.issue .symbol .icon { width: 20px; height: 20px; }
.emergency .symbol { color: var(--red); background: color-mix(in srgb, var(--red) 11%, var(--panel)); }
.sub { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 12.5px; color: var(--muted); font-weight: 400; margin-top: 3px; line-height: 1.35; }
.sub .icon { width: 14px; height: 14px; }
.state { display: inline-flex; align-items: center; gap: 7px; }
.state::before { content: ''; width: 7px; height: 7px; background: var(--tone,var(--teal)); border-radius: 50%; flex: none; }
.emergency .due { color: var(--red); font-weight: 600; }
.due { white-space: nowrap; font-size: 13px; }
footer { border-top: 1px solid var(--line); padding: 14px var(--space); }
footer .buttons { gap: 6px; }
footer button { padding: 0; min-height: 32px; width: 32px; border-radius: 7px; }
dialog .buttons { justify-content: end; }
@media (max-width: 1010px) {
  .metrics button { gap: 8px; padding-left: 12px; font-size: 12px; }
  .metrics .symbol { width: 35px; height: 35px; }
  th:first-child { width: 34%; }
  th:nth-child(3) { width: 17%; }
  th:nth-child(4) { width: 18%; }
  th:nth-child(5) { width: 11%; }
  .issue { gap: 8px; }
  .tabs { column-gap: 16px; }
}
@media (max-width: 865px) {
  .issue .symbol, .tabs .count, .block-filter .icon { display: none; }
  .metrics button { position: relative; }
  .metrics .symbol { position: absolute; top: 1px; right: 10px; width: 28px; height: 28px; border-radius: 8px; }
  .metrics .icon { width: 16px; height: 16px; }
  .metrics strong { font-size: 24px; }
  .paper-head button:not(.icon-button) { padding-inline: 11px; }
  .queue td { font-size: 13px; }
  .issue strong { font-size: 14px; }
  .urgency { padding: 4px 6px; font-size: 11.5px; }
}
@media (max-width: 750px) {
  .metrics { grid-template-columns: repeat(6,minmax(0,1fr)); padding: 14px 0; row-gap: 16px; }
  .metrics button { grid-column: span 2; padding-inline: 10px 2px; }
  .metrics button:nth-child(n+4) { grid-column: span 3; }
  .metrics button:nth-child(4) { border-left: none; }
  .paper-head { display: grid; grid-template-columns: minmax(0,1fr) auto; padding-bottom: 14px; }
  .input-icon { width: 100%; }
  .paper-head .add { grid-column: 2; grid-row: 1; }
  .paper-head h1 { font-size: 19px; }
  .tabs { gap: 6px; }
  .block-filter { margin-left: 0; }
  .block-filter select { font-size: 13px; }
  thead { display: none; }
  table, tbody { display: block; }
  tbody tr { display: grid; grid-template-columns: auto 1fr auto; align-items: center; padding: 16px var(--space); gap: 10px; border-bottom: 1px solid var(--line); }
  tbody tr:last-child { border: none; }
  .late td:first-child { box-shadow: none; }
  .late { box-shadow: inset 3px 0 var(--red); }
  tbody tr td { padding: 0; border: none; }
  td:first-child { grid-column: 1/3; }
  td:last-child { grid-area: 1/3; text-align: right; }
  .issue .symbol { display: grid; }
  .location { grid-column: 1/-1; display: flex; align-items: center; gap: 6px; }
  .location .sub { margin: 0; }
  .due { text-align: right; }
  .refresh { order: 3; flex-basis: 100%; }
}
@media (max-width: 435px) {
  .paper-head { gap: 9px 6px; }
  .paper-head button:not(.icon-button) { padding-inline: 8px; gap: 4px; font-size: 12px; }
  .paper-head h1 { font-size: 17px; }
  .input-icon input { font-size: 13px; padding-left: 31px; padding-right: 3px; }
  .input-icon button { width: 30px; }
  .metrics .symbol { width: 23px; height: 23px; border-radius: 6px; }
  .metrics button { font-size: 11.5px; }
  .metrics strong { font-size: 22px; }
  .issue .symbol { display: none; }
  .queue tr { gap: 8px; }
  .due { font-size: 12px; }
}
@media (pointer: coarse) {
  footer button { min-height: 44px; width: 44px; }
}
</style>
