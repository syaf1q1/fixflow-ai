<script setup lang="ts">
// Staff and admin: how the office is doing over the last 7, 30 or 90 days (FR-34). Counts only, no resident details.
definePageMeta({ roles: ['staff', 'admin'] })

interface Count { key: string, count: number }
interface Stats {
  days: number
  from: string
  to: string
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
  ai: { calls: number, failed: number, avg_seconds: number, cost_usd: number, cost_per_ticket_usd: number | null, other_cost_usd: number }
}

const PERIODS = [7, 30, 90]
const URGENCY_LABELS: Record<string, string> = { emergency: 'Emergency', high: 'High', normal: 'Normal', low: 'Low' }
const BLOCK_LABELS: Record<string, string> = { A: 'Block A', B: 'Block B', not_set: 'No unit given (logged by staff)' }

const api = useApi()
const days = ref(30)
const stats = ref<Stats | null>(null)
const error = ref('')
const showTable = ref(false)

async function load() {
  try {
    stats.value = await api<Stats>('/stats', { query: { days: days.value } })
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the stats.')
  }
}
watch(days, load)
onMounted(load)

const busiest = computed(() => Math.max(1, ...(stats.value?.per_day.map(d => d.count) ?? [1])))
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
        <h1>Stats</h1>
        <p class="hint">
          Tickets reported from {{ stats ? dayLabel(stats.from) : '…' }} to {{ stats ? dayLabel(stats.to) : '…' }}
          (Malaysia time). Counts only – no resident details.
        </p>
      </div>
      <div class="periods" role="group" aria-label="Period">
        <button v-for="p in PERIODS" :key="p" type="button" :class="{ secondary: days !== p }" :aria-pressed="days === p" @click="days = p">
          Last {{ p }} days
        </button>
      </div>
    </div>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <template v-if="stats">
      <div class="tiles">
        <div class="card tile">
          <span class="hint">Reports received</span><strong>{{ stats.tickets.received }}</strong>
          <span class="hint">{{ stats.tickets.still_open }} still open · {{ stats.tickets.joined }} joined to another ticket</span>
        </div>
        <div class="card tile">
          <span class="hint">Closed within the target time</span><strong>{{ pct(stats.closing.on_time_pct) }}</strong>
          <span class="hint">{{ stats.closing.on_time }} of {{ stats.closing.closed }} closed tickets</span>
        </div>
        <div class="card tile">
          <span class="hint">Residents who said "fixed"</span><strong>{{ pct(stats.feedback.fixed_pct) }}</strong>
          <span class="hint">{{ stats.feedback.fixed }} 👍 · {{ stats.feedback.not_fixed }} 👎 · {{ stats.feedback.reopened }} reopened</span>
        </div>
        <div class="card tile">
          <span class="hint">Answered by the AI with a house rule</span><strong>{{ pct(stats.tickets.auto_replied_pct) }}</strong>
          <span class="hint">{{ stats.tickets.auto_replied }} report{{ stats.tickets.auto_replied === 1 ? '' : 's' }} needed no staff time</span>
        </div>
        <div class="card tile">
          <span class="hint">AI cost per report</span>
          <strong>{{ stats.ai.cost_per_ticket_usd === null ? '–' : `US$${stats.ai.cost_per_ticket_usd.toFixed(5)}` }}</strong>
          <span class="hint">{{ stats.ai.calls }} AI calls, {{ stats.ai.failed }} failed, {{ stats.ai.avg_seconds }} s each</span>
        </div>
      </div>

      <div class="card">
        <div class="page-head">
          <h2><FlowIcon name="calendar" />Reports per day</h2>
          <button type="button" class="secondary" :aria-expanded="showTable" @click="showTable = !showTable">
            {{ showTable ? 'Show chart' : 'Show as table' }}
          </button>
        </div>
        <div v-if="!showTable" class="days" :style="{ '--n': stats.per_day.length }" role="img"
             :aria-label="`Reports per day, highest ${busiest}`">
          <span class="axis">{{ busiest }}</span>
          <div class="plot">
            <span v-for="d in stats.per_day" :key="d.day" class="day" :title="`${dayLabel(d.day)}: ${d.count} report${d.count === 1 ? '' : 's'}`">
              <span class="day-fill" :style="{ height: `${100 * d.count / busiest}%` }" />
            </span>
          </div>
          <span class="axis bottom">{{ dayLabel(stats.from) }}</span>
          <span class="axis bottom end">{{ dayLabel(stats.to) }}</span>
        </div>
        <table v-else>
          <thead><tr><th>Day</th><th>Reports</th></tr></thead>
          <tbody>
            <tr v-for="d in stats.per_day.filter(x => x.count)" :key="d.day"><td>{{ dayLabel(d.day) }}</td><td>{{ d.count }}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="grid">
        <div class="card"><h2><FlowIcon name="tag" />By type</h2><StatBars :rows="stats.by_type" /></div>
        <div class="card"><h2><FlowIcon name="send" />By route (decided by code)</h2><StatBars :rows="stats.by_route" :labels="ROUTE_LABELS" /></div>
        <div class="card"><h2><FlowIcon name="siren" />By urgency</h2><StatBars :rows="stats.by_urgency" :labels="URGENCY_LABELS" /></div>
        <div class="card">
          <h2><FlowIcon name="building" />By block and channel</h2>
          <h3>Block</h3>
          <StatBars :rows="stats.by_block" :labels="BLOCK_LABELS" />
          <h3>How it reached the office</h3>
          <StatBars :rows="stats.by_source" :labels="SOURCE_LABELS" />
        </div>
      </div>

      <div class="card">
        <h2><FlowIcon name="clock" />Time to close (tickets closed in this period)</h2>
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
        <h2><FlowIcon name="briefcase" />JMB panel contractors (jobs on tickets reported in this period)</h2>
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
        AI cost on tickets: US${{ stats.ai.cost_usd.toFixed(4) }}. Other AI use in this period (evaluation runs and
        renovation summaries): US${{ stats.ai.other_cost_usd.toFixed(4) }}.
      </p>
    </template>
  </section>
</template>

<style scoped>
section { display: grid; gap: var(--gap); }
.periods { display: flex; gap: 6px; flex-wrap: wrap; }
.tiles { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: var(--gap); }
.tile { display: grid; gap: 4px; align-content: start; }
.tile strong { font-size: clamp(24px, 2.2vw, 32px); line-height: 1.15; font-weight: 800; letter-spacing: -.02em; }
.tile > * + * { margin-top: 0; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--gap); }
h2 { display: flex; align-items: center; gap: 8px; }
h3 { color: var(--muted); font-size: 13px; font-weight: 650; text-transform: uppercase; letter-spacing: .04em; }
.days { display: grid; grid-template-columns: 32px 1fr 1fr; grid-template-rows: 160px auto; column-gap: 8px; }
.axis { font-size: 12px; color: var(--muted); }
.axis.bottom { grid-row: 2; grid-column: 2; padding-top: 4px; }
.axis.bottom.end { grid-column: 3; text-align: right; }
.plot {
  grid-row: 1; grid-column: 2 / 4; display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 2px;
  align-items: end; border-bottom: 1px solid var(--line); background: linear-gradient(var(--line), var(--line)) top / 100% 1px no-repeat;
}
.day { height: 100%; display: flex; align-items: flex-end; border-radius: 4px 4px 0 0; }
.day:hover { background: var(--soft); }
.day-fill { display: block; width: 100%; max-width: 28px; margin-inline: auto; background: var(--accent); border-radius: 4px 4px 0 0; }
td.late { color: var(--red); font-weight: 650; }
td.good { color: var(--success); font-weight: 650; }
td .icon { width: 15px; height: 15px; }
th, td { padding: 10px 12px; }
.error { color: var(--red); }
@media (max-width: 1200px) { .tiles { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 860px) { .tiles, .grid { grid-template-columns: minmax(0, 1fr); } }
</style>
