<script setup lang="ts">
// The stats endpoint always belongs to the selected property, including on Portfolio.
interface Reports {
  per_day: { day: string, count: number }[]
  by_urgency: { key: string, count: number }[]
  tickets: { received: number, auto_replied: number, still_open: number }
}
const { state } = useProperty()
const api = useApi()
const days = ref(30)
const reports = ref<Reports | null>(null)
const error = ref('')
const palette: Record<string, string> = { normal: '#008653', low: '#65d8af', high: '#f2b34c', emergency: '#df5950' }
const parts = computed(() => {
  let end = 0
  return (reports.value?.by_urgency ?? []).map(row => {
    const start = end
    end += 100 * row.count / (reports.value?.tickets.received || 1)
    return { ...row, start, end, color: palette[row.key] ?? '#87968e' }
  })
})
const ring = computed(() => {
  if (!reports.value?.tickets.received || !parts.value.length) return 'var(--soft)'
  if (parts.value.length === 1) return parts.value[0]!.color
  return 'conic-gradient(' + parts.value.map(p => p.color + ' ' + p.start + '% ' + p.end + '%').join(',') + ')'
})

let version = 0
async function load() {
  const request = ++version
  reports.value = null
  error.value = ''
  try {
    const result = await api<Reports>('/stats', { query: { days: days.value } })
    if (version === request) reports.value = result
  } catch (e) {
    if (version === request) error.value = errorMessage(e, 'Unable to load report charts.')
  }
}
watch(days, load)
onMounted(load)
</script>

<template>
  <div class="insights">
    <div class="card volume">
      <div class="page-head">
        <h2>Report activity</h2>
        <div class="segments" role="group" aria-label="Report period">
          <button v-for="n in [7,30,90]" :key="n" :aria-pressed="days === n" @click="days = n">{{ n }} days</button>
        </div>
      </div>
      <p class="scope"><FlowIcon name="pin" />{{ state.current?.name ?? 'Selected property' }} · Daily reports</p>
      <p v-if="error" class="error" role="alert">{{ error }} <button class="secondary" @click="load">Retry</button></p>
      <template v-else-if="reports">
        <dl>
          <div><dt>Received</dt><dd>{{ reports.tickets.received }}</dd></div>
          <div><dt>Still open</dt><dd>{{ reports.tickets.still_open }}</dd></div>
          <div><dt>Auto-replied</dt><dd>{{ reports.tickets.auto_replied }}</dd></div>
        </dl>
        <ReportChart :days="reports.per_day" />
      </template>
      <p v-else class="hint" role="status">Loading reports…</p>
    </div>
    <div class="card breakdown">
      <div class="page-head">
        <h2>Reports by urgency</h2>
        <NuxtLink to="/stats" aria-label="View full stats"><FlowIcon name="upRight" /></NuxtLink>
      </div>
      <p class="scope">{{ state.current?.name ?? 'Selected property' }} · {{ days }} days</p>
      <template v-if="reports">
        <div class="ring" :style="{ background: ring }">
          <div><strong>{{ reports.tickets.received }}</strong>Reports</div>
        </div>
        <ul v-if="parts.length">
          <li v-for="part in parts" :key="part.key">
            <i :style="{ background: part.color }" />{{ part.key === 'not_set' ? 'Unsorted' : part.key }}
            <b>{{ part.count }}</b><span>{{ (part.end - part.start).toFixed(1) }}%</span>
          </li>
        </ul>
        <p v-else class="hint">No reports in this period.</p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.insights { display: grid; grid-template-columns: minmax(0, 2.1fr) minmax(275px, 1fr); gap: var(--gap); }
.volume, .breakdown { min-height: 288px; }
.page-head { min-height: 30px; }
.page-head a { display: grid; place-items: center; border-radius: 6px; width: 30px; height: 30px; }
.page-head a:hover { background: var(--tint); }
.scope { font-size: 13.5px; color: var(--muted); display: flex; align-items: center; gap: 4px; margin-top: 2px; }
.scope .icon { width: 14px; height: 14px; }
.segments { display: flex; background: var(--soft); padding: 2px; border-radius: 8px; }
.segments button { font-size: 13.5px; min-height: 27px; color: var(--muted); font-weight: 500; padding: 3px 10px; border-radius: 6px; background: none; }
.segments button:hover:not(:disabled), .segments button[aria-pressed=true] { background: var(--tint); color: var(--accent); }
dl { display: flex; gap: clamp(20px, 3vw, 50px); }
dl dt { font-size: 13.5px; }
dl dd { font-weight: 500; font-size: 18px; }
dl > :first-child dd { color: var(--accent); }
.volume { --plot-height: 122px; }
.ring { margin: 12px auto; display: grid; place-items: center; border-radius: 50%; width: 128px; aspect-ratio: 1; }
.ring div { display: grid; place-content: center; text-align: center; height: 79%; aspect-ratio: 1; background: var(--panel); color: var(--muted); font-size: 13.5px; border-radius: 50%; line-height: 1.2; }
.ring strong { font-size: 26px; color: var(--ink); letter-spacing: -.04em; }
ul { list-style: none; padding: 0; }
li { display: flex; align-items: center; gap: 8px; text-transform: capitalize; font-size: 14px; line-height: 1.6; }
li i { width: 8px; height: 8px; border-radius: 50%; }
li b { margin-left: auto; font-weight: 500; }
li span { width: 52px; text-align: right; color: var(--muted); }
@container workspace (max-width: 755px) {
  .insights { grid-template-columns: minmax(0,1fr); }
  .breakdown { display: grid; grid-template-columns: auto 1fr; column-gap: 16px; min-height: 0; align-items: center; }
  .breakdown :is(.page-head,.scope) { grid-column: 1/-1; }
  .ring { width: clamp(82px,25vw,125px); margin: 12px auto 0; }
  .ring strong { font-size: 20px; }
  .breakdown li { font-size: 13.5px; gap: 5px; }
  li span { width: 44px; }
}
@container workspace (max-width: 415px) {
  .volume .page-head { gap: 6px; }
  .volume .scope { margin-top: 8px; }
  dl { justify-content: space-between; gap: 6px; }
  .breakdown { column-gap: 8px; }
}
</style>
