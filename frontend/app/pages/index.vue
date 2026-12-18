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

const { areaLabel, areaCodes } = usePropertyAreas()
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

// Keep the queue immediately available on phones. Charts can be toggled independently of the filters.
const insights = ref(window.matchMedia('(min-width: 961px)').matches)
const { state: property } = useProperty()
const { user } = useAuth()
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
  { key: 'open', title: 'Open', color: '#0d986e' },
  { key: 'progress', title: 'In progress', color: '#d89623' },
  { key: 'approval', title: 'Needs approval', color: '#8865bb' },
  { key: 'closed', title: 'Closed', color: '#77828f' },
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
    <NuxtLink v-if="user?.role === 'manager' && property.current" to="/portfolio#map" class="button back-hq"
              title="Back to the HQ Dashboard (all properties)"><FlowIcon name="left" />Back to HQ</NuxtLink>
    <PropertyHero v-if="property.current" :property="property.current" :open="summary?.open" />
    <div class="toolbar">
      <div class="heading">
        <p class="eyebrow">Property operations</p>
        <h1>Ticket board</h1>
      </div>
      <form role="search" @submit.prevent="search()">
        <input v-model="filters.q" type="search" maxlength="100" placeholder="Search tickets…" aria-label="Search by ticket or words" @input="search(350)">
        <button class="icon-button" aria-label="Search"><FlowIcon name="search" /></button>
      </form>
      <button class="secondary filter-button" :aria-expanded="showFilters" aria-controls="ticket-filters" @click="showFilters = !showFilters">
        <FlowIcon name="filter" />Filters{{ filterCount ? ' (' + filterCount + ')' : '' }}
      </button>
      <button v-if="property.current && !hasFilters && !expanded && !showFilters" class="secondary charts" :aria-expanded="insights" @click="insights = !insights">
        <FlowIcon name="charts" />{{ insights ? 'Hide charts' : 'Show charts' }}
      </button>
    </div>
    <div class="metrics" aria-label="Ticket summary">
      <button v-for="metric in metrics" :key="metric.key" class="metric card" :class="'tone-' + metric.key" @click="shortcut(metric.key)">
        <span class="metric-label"><FlowIcon :name="metric.icon" />{{ metric.label }}</span>
        <strong>{{ summary?.[metric.key] ?? '–' }}</strong>
        <FlowIcon name="upRight" />
      </button>
    </div>
    <TicketInsights v-if="insights && property.current" v-show="!hasFilters && !expanded && !showFilters" />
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
        <label class="field">{{ areaLabel }}
          <select v-model="filters.block" :aria-label="areaLabel" @change="search()">
            <option value="">All {{ areaLabel.toLowerCase() }}s</option><option v-for="code in areaCodes" :key="code" :value="code">{{ areaLabel }} {{ code }}</option>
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
        <span v-if="filters.block">{{ areaLabel }} {{ filters.block }}</span>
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
  </section>
</template>

<style scoped>
.toolbar { display: flex; align-items: center; gap: 10px; }
.heading { margin-right: auto; }
.toolbar form { width: clamp(190px,23vw,390px); position: relative; }
.toolbar input { width: 100%; padding-left: 42px; }
.toolbar .icon-button { position: absolute; left: 1px; top: 50%; transform: translateY(-50%); background: transparent; }
.metric { position: relative; }
.metric > .icon { position: absolute; bottom: 16px; right: 16px; color: var(--muted); width: 16px; }
.metric:hover:not(:disabled) { background: var(--tint); border-color: var(--gold-line); }
.tone-emergency { --tone: var(--red); }
.tone-overdue { --tone: var(--amber); }
.tone-waiting_approval { --tone: var(--violet); }
:is(.tone-emergency,.tone-overdue) strong { color: var(--tone); }
.filters { align-items: end; }
.filters label { flex: 1 1 135px; }
.applied { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 14px; color: var(--accent); }
.applied button { padding: 5px 10px; min-height: 34px; font-size: 14px; }
.columns { display: grid; align-items: start; grid-template-columns: repeat(4,minmax(0,1fr)); gap: clamp(10px, 1vw, 18px); }
.columns.focused { grid-template-columns: minmax(0,1fr); }
@container workspace (max-width: 1000px) {
  .columns:not(.focused) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container workspace (max-width: 770px) {
  .toolbar { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 12px 8px; }
  .toolbar form { width: 100%; }
  .heading:not(:has(~ .charts)) { grid-column: 1/-1; }
  .toolbar .charts { grid-column: 2; grid-row: 1; }
  .toolbar .secondary { padding-inline: 10px; font-size: 14px; }
  .metric > .icon { display: none; }
  .metric { justify-content: space-between; }
  .metrics .metric-label { font-size: 13.5px; }
  .heading .eyebrow { font-size: 13px; }
  #ticket-filters .tabs { padding-top: 14px; }
}
@container workspace (max-width: 540px) {
  .columns:not(.focused) { grid-template-columns: minmax(0,1fr); }
  .metrics .metric-label { display: block; }
  .metric-label .icon { display: block; margin-bottom: 4px; }
  .metrics .metric { justify-content: space-between; }
}
/* The manager's way back to the HQ Dashboard, right above the property's banner. */
.back-hq { justify-self: start; align-self: flex-start; width: fit-content; gap: 6px; min-height: 40px; padding: 8px 16px 8px 12px; border-radius: 30px; font-size: 14px; text-decoration: none; }
.back-hq:hover { color: var(--gold); text-decoration: none; }
.back-hq .icon { width: 17px; height: 17px; }
</style>
