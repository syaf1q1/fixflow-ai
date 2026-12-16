<script setup lang="ts">
// Staff ticket monitoring screen (FR-21, FR-21a). Design: docs/WORKFLOWS.md, section 3.
// The order AND the pages come from the server (backend/app/sla.py, backend/app/paging.py): emergencies, then
// overdue, then the soonest due time. Each board column asks for its own page, so every ticket can be reached.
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
const filters = reactive({ urgency: '', type: '', block: '', status: '', q: '', mine: '' })
// One page per board column; the Closed column is newest-closed first. A filtered list uses `list` instead.
const BOARD_SIZE = 5
interface Lane { rows: TicketRow[], total: number, page: number, size: number }
const lane = (): Lane => ({ rows: [], total: 0, page: 1, size: BOARD_SIZE })
const lanes = reactive({ open: lane(), progress: lane(), approval: lane(), closed: lane() })
const list = reactive<Lane>({ rows: [], total: 0, page: 1, size: 25 })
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
  { key: 'open', label: 'Open tickets', icon: 'layers' },
  { key: 'emergency', label: 'Emergency', icon: 'siren' },
  { key: 'waiting_approval', label: 'Needs approval', icon: 'clipboard' },
  { key: 'overdue', label: 'Overdue', icon: 'clock' },
  { key: 'auto_replied_today', label: 'Auto-replied today', icon: 'send' },
]
const types = ['plumbing', 'electrical', 'lift', 'security', 'cleanliness', 'facilities', 'noise', 'renovation', 'other']
const showFilters = ref(false)
const extra = ref<'overdue' | 'today' | ''>('')
const filterCount = computed(() => [filters.type, filters.urgency, filters.status, filters.block, filters.mine, extra.value, tab.value !== 'active'].filter(Boolean).length)
const hasFilters = computed(() => Boolean(filterCount.value || filters.q))

// Never change workflow status here. The server puts each ticket in its column and keeps the queue order.
const columns = [
  { key: 'open', title: 'Open', color: '#084bf1' },
  { key: 'progress', title: 'In progress', color: '#2268ee' },
  { key: 'approval', title: 'Needs approval', color: '#7439ed' },
  { key: 'closed', title: 'Closed', color: '#16a34a' },
] as const
type Column = typeof columns[number]['key']
const expanded = ref<Column | null>(null)

const groups = computed(() => columns
  .filter(column => !expanded.value || column.key === expanded.value)
  .map(column => ({
    ...column,
    // FR-33: share of "is it fixed?" answers that said fixed, last 30 days
    title: column.key === 'closed' && summary.value?.answered_30d
      ? `Closed · 👍 ${Math.round(100 * summary.value.fixed_30d / summary.value.answered_30d)}% fixed`
      : column.title,
    lane: lanes[column.key],
  })))
const listMode = computed(() => Boolean(listTitle.value))
const shownTotal = computed(() => listMode.value ? list.total : lanes.open.total + lanes.progress.total + lanes.approval.total)
// An expanded column is a full list: more rows per page, back to 5 when the board comes back.
watch(expanded, (key, before) => {
  if (before) Object.assign(lanes[before], { page: 1, size: BOARD_SIZE })
  if (key) Object.assign(lanes[key], { page: 1, size: 25 })
})

// A number search can include closed or joined tickets, regardless of the selected list.
const listTitle = computed(() => {
  if (filters.q.trim()) return 'Search results'
  if (filters.mine) return 'My tickets'
  if (extra.value === 'overdue') return 'Overdue'
  if (extra.value === 'today') return 'Auto-replied today'
  if (filters.status) return STATUS_LABELS[filters.status] ?? filters.status
  if (filters.urgency === 'emergency') return 'Emergency'
  if (tab.value !== 'active') return TABS.find(item => item.value === tab.value)?.label
  return ''
})

let searchTimer: ReturnType<typeof setTimeout>
let requestNumber = 0
async function load() {
  clearTimeout(searchTimer)
  const request = ++requestNumber
  loading.value = true
  try {
    const shared: Record<string, string> = {}
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) shared[key] = value.trim()
    }
    const page = (target: Lane) => ({ page: String(target.page), page_size: String(target.size) })
    const ask = (query: Record<string, string>) => api<Paged<TicketRow>>('/complaints', { query })
    // A filtered list is one request; the board asks once per column (same block, type and urgency filters).
    const requests = listMode.value
      ? [ask({ ...shared, tab: tab.value, ...(extra.value ? { extra: extra.value } : {}), ...page(list) })]
      : [
          ...(['open', 'progress', 'approval'] as const).map(key => ask({ ...shared, tab: 'active', column: key, ...page(lanes[key]) })),
          ask({ ...shared, tab: 'closed', ...page(lanes.closed) }),
        ]
    const [totals, ...pages] = await Promise.all([api<Summary>('/complaints/summary'), ...requests])
    // An earlier search or scheduled refresh can finish after a newer filter change.
    if (request !== requestNumber) return
    const targets: Lane[] = listMode.value ? [list] : [lanes.open, lanes.progress, lanes.approval, lanes.closed]
    targets.forEach((target, index) => Object.assign(target, { rows: pages[index]!.items, total: pages[index]!.total }))
    summary.value = totals
    error.value = ''
    updatedAt.value = now.value = Date.now()
  } catch (e) {
    if (request === requestNumber) error.value = errorMessage(e, 'Could not load the tickets. Please try again.')
  } finally {
    if (request === requestNumber) loading.value = false
  }
}

function search(delay = 0) {
  // Invalidate the previous request before the debounce so old rows never appear under a new heading.
  requestNumber++
  clearTimeout(searchTimer)
  expanded.value = null
  for (const target of [list, ...Object.values(lanes)]) Object.assign(target, { rows: [], total: 0, page: 1 })
  updatedAt.value = null
  error.value = ''
  loading.value = true
  if (delay) searchTimer = setTimeout(load, delay)
  else load()
}

function resetFilters() {
  Object.assign(filters, { urgency: '', type: '', block: '', status: '', q: '', mine: '' })
  extra.value = ''
}

function clearFilters() {
  resetFilters()
  tab.value = 'active'
  search()
}

function showTab(value: Tab) {
  tab.value = value
  filters.urgency = ''
  filters.status = ''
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

// Another page or page size: reload with the same filters.
watch(() => [list.page, list.size, ...Object.values(lanes).flatMap(target => [target.page, target.size])].join(), () => {
  if (updatedAt.value) load()
})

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
  <section class="board">
    <div class="metrics" aria-label="Ticket summary">
      <button v-for="metric in metrics" :key="metric.key" :class="'tone-' + metric.key" @click="shortcut(metric.key)">
        <span>
          <FlowIcon :name="metric.icon" />
          <strong>{{ summary?.[metric.key] ?? '–' }}</strong>
          <span>{{ metric.label }}</span>
        </span>
      </button>
    </div>

    <div class="toolbar">
      <h1>Ticket board</h1>
      <form role="search" @submit.prevent="search()">
        <input v-model="filters.q" type="search" maxlength="100" placeholder="Search tickets..." aria-label="Search by ticket or words" @input="search(350)">
        <button class="icon-button" aria-label="Search"><FlowIcon name="search" /></button>
      </form>
      <button class="secondary filter-button" :aria-expanded="showFilters" aria-controls="ticket-filters" @click="showFilters = !showFilters">
        <FlowIcon name="filter" />Filters{{ filterCount ? ' (' + filterCount + ')' : '' }}
      </button>
      <button class="add" @click="logDialog?.showModal()"><FlowIcon name="plus" />Log complaint</button>
    </div>

    <div v-show="showFilters" id="ticket-filters" class="paper">
      <nav class="tabs" aria-label="Ticket lists">
        <button v-for="item in TABS" :key="item.value" :class="{ active: tab === item.value }"
                :aria-pressed="tab === item.value" @click="showTab(item.value)">
          {{ item.label }}
          <span v-if="summary && item.value === 'active'" class="count">{{ summary.open }}</span>
          <span v-if="summary && item.value === 'approval'" class="count" title="Waiting for a decision">{{ summary.waiting_approval }}</span>
        </button>
      </nav>
      <div class="filters">
        <label class="field">Block
          <select v-model="filters.block" aria-label="Block" @change="search()">
            <option value="">All blocks</option><option value="A">Block A</option><option value="B">Block B</option>
          </select>
        </label>
        <label class="field">Urgency
          <select v-model="filters.urgency" @change="search()">
            <option value="">Any urgency</option><option value="emergency">Emergency</option>
            <option value="high">High</option><option value="normal">Normal</option><option value="low">Low</option>
          </select>
        </label>
        <label class="field">Type
          <select v-model="filters.type" @change="search()">
            <option value="">Any type</option>
            <option v-for="type in types" :key="type" :value="type">{{ type.charAt(0).toUpperCase() + type.slice(1) }}</option>
          </select>
        </label>
        <label class="field">Status
          <select v-model="filters.status" @change="search()">
            <option value="">Any status</option>
            <option v-for="(label, value) in STATUS_LABELS" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <label class="field">Responsible
          <select v-model="filters.mine" @change="search()">
            <option value="">Anyone</option><option value="true">Only my tickets</option>
          </select>
        </label>
        <button class="secondary" @click="clearFilters">Clear filters</button>
      </div>
    </div>
    <div v-if="(!showFilters && hasFilters) || expanded" class="applied">
      <template v-if="!showFilters">
        <span v-if="filters.block">Block {{ filters.block }}</span>
        <span v-if="filters.urgency" class="capitalize">{{ filters.urgency }}</span>
        <span v-if="filters.type" class="capitalize">{{ filters.type }}</span>
        <span v-if="filters.status">{{ STATUS_LABELS[filters.status] }}</span>
        <span v-if="extra">{{ extra === 'overdue' ? 'Overdue' : 'Received today' }}</span>
        <button v-if="hasFilters" class="secondary" @click="clearFilters"><FlowIcon name="x" />Clear filters</button>
      </template>
      <button v-if="expanded" class="secondary" @click="expanded = null"><FlowIcon name="layers" />Show all columns</button>
    </div>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <div v-if="!updatedAt && loading" class="card empty" role="status">Loading tickets…</div>
    <div v-else-if="!shownTotal && !lanes.closed.total && (error || hasFilters)" class="card empty" role="status">
      <FlowIcon name="ticket" />
      <h2>{{ error ? 'Tickets unavailable' : 'No matching tickets' }}</h2>
      <button v-if="error" class="secondary" @click="load">Try again</button>
      <p v-else>Try another search or clear the filters.</p>
    </div>
    <TicketColumn v-else-if="listTitle" v-model:page="list.page" v-model:page-size="list.size" :title="listTitle"
                  :rows="list.rows" :total="list.total" :now="now" expanded :can-expand="false" :sizes="LIST_SIZES" />
    <div v-else class="columns" :class="{ focused: expanded }" :aria-busy="loading">
      <TicketColumn v-for="column in groups" :key="column.key" v-model:page="column.lane.page"
                    v-model:page-size="column.lane.size" :title="column.title" :rows="column.lane.rows"
                    :total="column.lane.total" :now="now" :style="{ '--dot': column.color }"
                    :expanded="!!expanded" can-expand :sizes="expanded ? LIST_SIZES : undefined"
                    @toggle="expanded = expanded ? null : column.key" />
    </div>
    <footer class="page-head note">
      <span v-if="updatedAt" aria-live="polite">
        {{ expanded ? groups[0]?.lane.total : shownTotal }} {{ listMode || expanded ? 'matching' : 'open' }} tickets
      </span>
      <span>Refreshes every {{ REFRESH_SECONDS }}s
        <template v-if="loading"> · Updating…</template>
        <template v-else-if="updatedAt"> · Updated {{ new Date(updatedAt).toLocaleTimeString('en-MY', { timeZone: 'Asia/Kuala_Lumpur' }) }}</template>
      </span>
    </footer>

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
.metrics {
  display: grid;
  grid-template-columns: 1fr 1fr 1.13fr .92fr 1.23fr;
  align-items: center;
  padding: 10px 0;
  border: 1px solid #dbe8fc;
  background: white;
  border-radius: 16px;
  box-shadow: 0 2px 5px #225ab00a, 0 5px 15px #1949860c;
}
.metrics button {
  --tone: #113c72;
  min-width: 0;
  color: var(--ink);
  position: relative;
  padding: 0 clamp(6px, 1.1vw, 20px);
  background: none;
  font-weight: 550;
  font-size: clamp(13px, 1.13vw, 17px);
}
.metrics button + button::before {
  content: '';
  position: absolute;
  height: 75%;
  left: 0;
  width: 1px;
  background: #c4d2e6;
}
.metrics button > span {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 1;
  gap: clamp(7px, .74vw, 12px);
  padding: 9px 4px;
  border-radius: 12px;
}
.metrics button:hover:not(:disabled) { background: none; }
.metrics button:hover > span { background: var(--tint); }
.metrics strong { font-size: clamp(24px, 2.25vw, 34px); line-height: 1.1; color: var(--tone); font-weight: 800; letter-spacing: -.025em; }
.metrics .icon { color: var(--tone); width: clamp(23px,2.2vw,34px); height: auto; }
.metrics .tone-open { --tone: var(--accent); }
.metrics .tone-emergency { --tone: var(--red); color: var(--red); }
.metrics .tone-emergency > span { background: #ffedf0; }
.metrics .tone-emergency:hover > span { background: #ffdee3; }
.metrics .tone-overdue { --tone: #c44700; }
.toolbar { display: flex; align-items: center; gap: clamp(10px, 1.1vw, 18px); padding: 3px 0; }
.toolbar h1 { margin-right: auto; letter-spacing: -.04em; font-size: clamp(28px,2.4vw,38px); font-weight: 780; }
.toolbar form { width: min(30vw, 460px); position: relative; }
.toolbar input, .toolbar button:not(.icon-button) {
  min-height: clamp(44px, 3.45vw, 52px);
  font-size: clamp(15px, 1.14vw, 18px);
  border-radius: 12px;
}
.toolbar input { width: 100%; padding-left: 48px; }
.toolbar .icon { width: 22px; height: 22px; }
.toolbar .icon-button { position: absolute; left: 5px; top: 50%; transform: translateY(-50%); background: transparent; }
.toolbar button:not(.icon-button) { padding-inline: clamp(14px, 1.6vw, 25px); gap: 9px; }
.filters { align-items: end; }
.filters label { flex: 1 1 135px; }
.applied { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 14px; color: var(--blue); }
.applied button { padding: 5px 10px; min-height: 34px; font-size: 13px; }
.columns { display: grid; align-items: start; grid-template-columns: repeat(4,minmax(0,1fr)); gap: clamp(12px, 1.1vw, 18px); }
.columns.focused { grid-template-columns: minmax(0,1fr); }
dialog .buttons { justify-content: end; }
@media (max-width: 1280px) {
  .columns:not(.focused) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 1080px) {
  .metrics button > span { flex-wrap: wrap; gap: 3px 8px; }
  .metrics button > span > span { flex-basis: 100%; }
  .metrics button { font-size: 13px; }
  .metrics { padding: 6px 0; }
}
@media (max-width: 890px) {
  .columns { grid-template-columns: minmax(0, 1fr); }
  .toolbar h1 { font-size: 25px; }
  .toolbar button:not(.icon-button) { padding-inline: 12px; font-size: 14px; }
  .toolbar form { width: 27vw; }
}
@media (max-width: 710px) {
  .toolbar { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 12px 9px; padding: 0; }
  .toolbar form { width: 100%; }
  .toolbar .add { grid-column: 2; grid-row: 1; }
  .metrics { grid-template-columns: repeat(6, minmax(0,1fr)); row-gap: 4px; }
  .metrics button { grid-column: span 2; padding-inline: 3px; }
  .metrics button:nth-child(n+4) { grid-column: span 3; }
  .metrics button:nth-child(4)::before { display: none; }
  .metrics button > span { padding: 6px 1px; gap: 3px 6px; }
  .metrics button > span > span { flex-basis: auto; }
  #ticket-filters .tabs { padding-top: 14px; }
}
@media (max-width: 520px) {
  .metrics button { font-size: 12px; }
  .metrics button > span > span { flex-basis: 100%; }
  .metrics strong { font-size: 22px; }
  .metrics .icon { width: 20px; }
  .toolbar h1 { font-size: clamp(18px,5.6vw,25px); }
  .toolbar .icon { width: 18px; height: 18px; }
  .toolbar .icon-button { left: 0; width: 34px; }
  .toolbar input { padding-left: 33px; font-size: 14px; }
  .toolbar button:not(.icon-button) { padding-inline: 9px; gap: 6px; font-size: 13px; }
  .toolbar .add { white-space: nowrap; }
}
@media (max-width: 380px) {
  .metrics button { font-size: 11px; }
  .toolbar button:not(.icon-button) { padding-inline: 7px; font-size: 12px; }
  .toolbar input { padding-right: 3px; font-size: 13px; }
}
</style>
