<script setup lang="ts">
// Staff and admin: how the office is doing (FR-34), with filters, CSV export and print / PDF (FR-36, improvement
// guide item 2). The period is the last 7, 30 or 90 days or any date range; block, type, urgency, status and
// contractor filters apply to EVERY number on the page and to the export. Counts only, no resident details.
definePageMeta({ roles: ['staff', 'admin'] })

interface Count { key: string, count: number }
interface Stats {
  days: number
  from: string
  to: string
  filters: string[] // the active filters in words, e.g. "Block A", "Type: electrical"
  companies: { id: number, name: string, trade: string }[]
  tickets: { received: number, auto_replied: number, auto_replied_pct: number | null, joined: number, still_open: number }
  per_day: { day: string, count: number }[]
  by_type: Count[]
  by_route: Count[]
  by_urgency: Count[]
  by_block: Count[]
  by_source: Count[]
  closing: {
    closed: number, on_time: number, on_time_pct: number | null
    by_urgency: { urgency: string, target_hours: number, closed: number, median_hours: number, on_time: number }[]
  }
  feedback: { fixed: number, not_fixed: number, reopened: number, fixed_pct: number | null }
  contractors: { company: string, trade: string, jobs: number, finished: number, open: number, cancelled: number, late: number }[]
  ai: { calls: number, failed: number, avg_seconds: number, cost_usd: number, cost_per_ticket_usd: number | null, other_cost_usd: number | null }
}

const PERIODS = [7, 30, 90]
const URGENCY_LABELS: Record<string, string> = { emergency: 'Emergency', high: 'High', normal: 'Normal', low: 'Low' }

const TYPES = ['plumbing', 'electrical', 'lift', 'security', 'cleanliness', 'facilities', 'noise', 'renovation', 'other']

const { areaLabel, areaCodes } = usePropertyAreas()
const api = useApi()
// A preset (days) OR a date range: picking one clears the other.
const period = reactive({ days: 30 as number | null, from: '', to: '' })
const filters = reactive({ block: '', type: '', urgency: '', status: '', company: '' })
const stats = ref<Stats | null>(null)
const blockLabels = computed(() => Object.fromEntries((stats.value?.by_block ?? []).map(({ key }) =>
  [key, key === 'not_set' ? 'No unit given (logged by staff)' : areaLabel.value + ' ' + key])))
const error = ref('')
const showTable = ref(false)
const exporting = ref(false)

const query = computed(() => {
  const out: Record<string, string> = {}
  if (period.from || period.to) {
    if (period.from) out.date_from = period.from
    if (period.to) out.date_to = period.to
  } else {
    out.days = String(period.days ?? 30)
  }
  for (const [key, value] of Object.entries(filters)) {
    if (value) out[key] = value
  }
  return out
})
const filtered = computed(() => Object.values(filters).some(Boolean))

function preset(days: number) {
  Object.assign(period, { days, from: '', to: '' })
}
function range() {
  period.days = period.from || period.to ? null : 30 // both dates cleared: back to the last 30 days
}
function clearFilters() {
  Object.assign(filters, { block: '', type: '', urgency: '', status: '', company: '' })
}

let requestNumber = 0
async function load() {
  const request = ++requestNumber
  try {
    const result = await api<Stats>('/stats', { query: query.value })
    if (request !== requestNumber) return // a newer filter change was faster
    stats.value = result
    error.value = ''
  } catch (e) {
    if (request === requestNumber) error.value = errorMessage(e, 'Could not load the stats.')
  }
}
watch(query, load)
onMounted(load)

// Every matching ticket (not one page) as CSV, with the period and filters at the top.
async function downloadCsv() {
  exporting.value = true
  error.value = ''
  try {
    const file = await api<Blob>('/stats/export.csv', { query: query.value, responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = `hunione-tickets-${stats.value?.from}-to-${stats.value?.to}.csv`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (e) {
    error.value = errorMessage(e, 'Could not make the CSV file.')
  } finally {
    exporting.value = false
  }
}
// The browser's print window: choose "Save as PDF" for a PDF of the page with its charts.
function printPage() {
  window.print()
}

const pct = (value: number | null) => value === null ? '–' : `${value}%`
const dayLabel = (day: string) => new Date(`${day}T00:00:00+08:00`).toLocaleDateString('en-MY', { day: 'numeric', month: 'short', timeZone: 'Asia/Kuala_Lumpur' })
function hours(value: number): string {
  if (value < 1) return `${Math.round(value * 60)} min`
  return value < 48 ? `${value} h` : `${Math.round(value / 24 * 10) / 10} days`
}
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <p class="eyebrow">Performance</p>
        <h1>Stats</h1>
        <p class="hint">
          {{ stats ? dayLabel(stats.from) : '…' }} – {{ stats ? dayLabel(stats.to) : '…' }} (Malaysia time)<template v-if="stats?.filters.length">
            · {{ stats.filters.map(label => label.replace(/^Block /, areaLabel + ' ')).join(' · ') }}</template>. Counts only – no resident details.
        </p>
      </div>
      <div class="buttons no-print">
        <button type="button" class="secondary" :disabled="exporting || !stats" @click="downloadCsv">
          <FlowIcon name="download" />{{ exporting ? 'Preparing…' : 'Download CSV' }}
        </button>
        <button type="button" class="secondary" :disabled="!stats" @click="printPage"><FlowIcon name="ticket" />Print / PDF</button>
      </div>
    </div>

    <form class="card stat-filters no-print" aria-label="Period and filters" @submit.prevent>
      <div class="periods" role="group" aria-label="Period">
        <button v-for="p in PERIODS" :key="p" type="button" :class="{ secondary: period.days !== p }"
                :aria-pressed="period.days === p" @click="preset(p)">
          Last {{ p }} days
        </button>
      </div>
      <label class="field">From <input v-model="period.from" type="date" aria-label="From date" :max="period.to || undefined" @change="range"></label>
      <label class="field">To <input v-model="period.to" type="date" aria-label="To date" :min="period.from || undefined" @change="range"></label>
      <label class="field">{{ areaLabel }}
        <select v-model="filters.block"><option value="">All {{ areaLabel.toLowerCase() }}s</option><option v-for="code in areaCodes" :key="code" :value="code">{{ areaLabel }} {{ code }}</option></select>
      </label>
      <label class="field">Type
        <select v-model="filters.type">
          <option value="">Any type</option>
          <option v-for="t in TYPES" :key="t" :value="t">{{ t.charAt(0).toUpperCase() + t.slice(1) }}</option>
        </select>
      </label>
      <label class="field">Urgency
        <select v-model="filters.urgency">
          <option value="">Any urgency</option>
          <option v-for="(label, value) in URGENCY_LABELS" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label class="field">Status
        <select v-model="filters.status">
          <option value="">Any status</option>
          <option v-for="(label, value) in STATUS_LABELS" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label class="field">Contractor
        <select v-model="filters.company">
          <option value="">Any contractor</option>
          <option v-for="c in stats?.companies ?? []" :key="c.id" :value="String(c.id)">{{ c.name }}</option>
        </select>
      </label>
      <button v-if="filtered" type="button" class="secondary" @click="clearFilters">Clear filters</button>
    </form>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <template v-if="stats">
      <div class="tiles">
        <div class="card tile">
          <span class="hint">Reports received <small>(report date)</small></span><strong>{{ stats.tickets.received }}</strong>
          <span class="hint">{{ stats.tickets.still_open }} still open · {{ stats.tickets.joined }} joined to another ticket</span>
        </div>
        <div class="card tile">
          <span class="hint">Closed within the target time <small>(closing date)</small></span><strong>{{ pct(stats.closing.on_time_pct) }}</strong>
          <span class="hint">{{ stats.closing.on_time }} of {{ stats.closing.closed }} closed tickets</span>
        </div>
        <div class="card tile">
          <span class="hint">Residents who said "fixed" <small>(answer date)</small></span><strong>{{ pct(stats.feedback.fixed_pct) }}</strong>
          <span class="hint">{{ stats.feedback.fixed }} 👍 · {{ stats.feedback.not_fixed }} 👎 · {{ stats.feedback.reopened }} reopened</span>
        </div>
        <div class="card tile">
          <span class="hint">Answered by the AI with a house rule</span><strong>{{ pct(stats.tickets.auto_replied_pct) }}</strong>
          <span class="hint">{{ stats.tickets.auto_replied }} report{{ stats.tickets.auto_replied === 1 ? '' : 's' }} needed no staff time</span>
        </div>
        <div class="card tile">
          <span class="hint">AI cost per report</span>
          <strong>{{ stats.ai.cost_per_ticket_usd === null || !stats.ai.calls ? '–' : `US$${stats.ai.cost_per_ticket_usd.toFixed(5)}` }}</strong>
          <span class="hint">{{ stats.ai.calls }} AI calls, {{ stats.ai.failed }} failed, {{ stats.ai.avg_seconds }} s each</span>
        </div>
      </div>

      <div class="card">
        <div class="page-head">
          <h2><FlowIcon name="calendar" />Reports per day <small class="basis">by report date</small></h2>
          <button type="button" class="secondary no-print" :aria-expanded="showTable" @click="showTable = !showTable">
            {{ showTable ? 'Show chart' : 'Show as table' }}
          </button>
        </div>
        <ReportChart v-if="!showTable" :days="stats.per_day" />
        <table v-else>
          <thead><tr><th>Day</th><th>Reports</th></tr></thead>
          <tbody>
            <tr v-for="d in stats.per_day.filter(x => x.count)" :key="d.day"><td>{{ dayLabel(d.day) }}</td><td>{{ d.count }}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="grid">
        <div class="card"><h2><FlowIcon name="tag" />By type <small class="basis">by report date</small></h2><StatBars :rows="stats.by_type" /></div>
        <div class="card"><h2><FlowIcon name="send" />By route (decided by code) <small class="basis">by report date</small></h2><StatBars :rows="stats.by_route" :labels="ROUTE_LABELS" /></div>
        <div class="card"><h2><FlowIcon name="siren" />By urgency <small class="basis">by report date</small></h2><StatBars :rows="stats.by_urgency" :labels="URGENCY_LABELS" /></div>
        <div class="card">
          <h2><FlowIcon name="building" />By {{ areaLabel.toLowerCase() }} and channel <small class="basis">by report date</small></h2>
          <h3>{{ areaLabel }}</h3>
          <StatBars :rows="stats.by_block" :labels="blockLabels" />
          <h3>How it reached the office</h3>
          <StatBars :rows="stats.by_source" :labels="SOURCE_LABELS" />
        </div>
      </div>

      <div class="card">
        <h2><FlowIcon name="clock" />Time to close <small class="basis">by closing date: tickets closed in this period</small></h2>
        <p v-if="!stats.closing.by_urgency.length" class="hint">No tickets were closed in this period.</p>
        <table v-else>
          <thead><tr><th>Urgency</th><th>Target</th><th>Closed</th><th>Typical time (median)</th><th>Within target</th></tr></thead>
          <tbody>
            <tr v-for="row in stats.closing.by_urgency" :key="row.urgency">
              <td>{{ URGENCY_LABELS[row.urgency] }}</td>
              <td>{{ hours(row.target_hours) }}</td>
              <td>{{ row.closed }}</td>
              <td>{{ hours(row.median_hours) }}</td>
              <td :class="row.on_time < row.closed ? 'late' : 'good'">
                {{ row.on_time }} of {{ row.closed }} <FlowIcon :name="row.on_time < row.closed ? 'siren' : 'check'" />
              </td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Measured from the resident's report to the close. A reopened ticket keeps its first report time.</p>
      </div>

      <div class="card">
        <h2><FlowIcon name="briefcase" />JMB panel contractors <small class="basis">by report date: jobs on tickets reported in this period</small></h2>
        <p v-if="!stats.contractors.length" class="hint">No jobs in this period.</p>
        <table v-else>
          <thead><tr><th>Company</th><th>Jobs</th><th>Finished</th><th>Still open</th><th>Cancelled</th><th>Went overdue</th></tr></thead>
          <tbody>
            <tr v-for="c in stats.contractors" :key="c.company">
              <td><strong>{{ c.company }}</strong> <span class="hint">({{ c.trade }})</span></td>
              <td>{{ c.jobs }}</td><td>{{ c.finished }}</td><td>{{ c.open }}</td><td>{{ c.cancelled }}</td>
              <td :class="{ late: c.late }">{{ c.late }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <p class="hint">
        AI cost on these tickets: US${{ stats.ai.cost_usd.toFixed(4) }}.
        <template v-if="stats.ai.other_cost_usd !== null">Other AI use in this period (evaluation runs and renovation
          summaries): US${{ stats.ai.other_cost_usd.toFixed(4) }}.</template>
        <template v-else>Other AI use (evaluation runs, renovation summaries) belongs to no ticket, so it is not shown
          while filters are set.</template>
      </p>
    </template>
  </section>
</template>

<style scoped>
section { display: grid; gap: var(--gap); }
.stat-filters > * + * { margin-top: 0; }
.periods { display: flex; gap: 6px; flex-wrap: wrap; }
.tiles { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: var(--gap); }
.tile { display: grid; gap: 4px; align-content: start; }
.tile strong { font-size: clamp(21px, 1.85vw, 29px); line-height: 1.15; font-weight: 800; letter-spacing: -.02em; }
.tile > * + * { margin-top: 0; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--gap); }
h2 { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.basis { font-size: 14px; font-weight: 500; color: var(--muted); letter-spacing: 0; }
.tile small { font-size: 14px; }
.stat-filters { display: flex; flex-wrap: wrap; align-items: end; gap: 10px 14px; }
.stat-filters .field { flex: 1 1 145px; min-width: 0; display: grid; gap: 4px; font-size: 14px; }
.stat-filters input, .stat-filters select { min-width: 0; width: 100%; }
@container workspace (max-width: 540px) {
  .periods { width: 100%; }
  .periods button { font-size: 13.5px; padding-inline: 5px; flex: 1; }
}
/* Print / Save as PDF: the numbers and charts only, with the period and filters in the heading. */
@media print {
  .no-print { display: none !important; }
  .tiles { grid-template-columns: repeat(5, minmax(0, 1fr)); }
  .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .card { break-inside: avoid; box-shadow: none; }
  :global(.fill) { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
}
h3 { color: var(--muted); font-size: 14px; font-weight: 500; text-transform: uppercase; letter-spacing: .04em; }
td.late { color: var(--red); font-weight: 500; }
td.good { color: var(--success); font-weight: 500; }
td .icon { width: 15px; height: 15px; }
th, td { padding: 10px 12px; }
.error { color: var(--red); }
@container workspace (max-width: 1000px) { .tiles { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@container workspace (max-width: 750px) { .tiles, .grid { grid-template-columns: minmax(0, 1fr); } }
</style>
