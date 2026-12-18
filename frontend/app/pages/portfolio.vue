<script setup lang="ts">
// The HQ Dashboard (FR-45, FR-55, Day 11): every property at a glance, so HQ sees which JMB needs help. No property is
// selected here; "Open dashboard" enters one, and "Back to HQ" (top bar) leaves it. The map shows each office's status
// (emergency, needs attention, closed for a holiday); branch notifications sit beside it (FR-57). The detailed
// per-property figures are in the CSV export. Counts only, no resident details.
import { CATEGORY, type Notice, relative } from '~/utils/notices'
import { stateLabel } from '~/utils/malaysia'
definePageMeta({ roles: ['manager'] })

interface Row {
  id: number, code: string, name: string, kind: string, active: boolean, units: number
  open: number, emergency: number, overdue: number, escalated: number, closed_30d: number
  on_time_pct: number | null, fixed_pct: number | null, fees_billed_rm: string, fees_outstanding_rm: string
  collection_rate: number | null, bookings_waiting: number, maintenance_late: number
  jmb_admins: number, staff: number, contractors: number
  status: 'ok' | 'attention' | 'emergency' | 'holiday' | 'inactive', latitude: number | null, longitude: number | null
  office_closed: boolean, holiday_title: string | null, reopens_on: string | null
  state: string | null, city: string | null, blocks: number
}
interface Portfolio { month: string, properties: Row[], totals: Record<string, number | string> }
const KINDS: Record<string, string> = { condominium: 'Condominium', serviced_apartment: 'Serviced apartments', apartment: 'Apartment', semi_d: 'Semi-D', terrace: 'Terrace' }

const route = useRoute()
const api = useApi()
const property = useProperty()
const data = ref<Portfolio | null>(null)
const notices = ref<Notice[]>([])
const error = ref('')
const unread = useState('notificationsUnread', () => ({ unread: 0, urgent_unread: 0 }))

onMounted(async () => {
  // Both at once: the dashboard does not wait for the notifications (or the other way round).
  api<{ items: Notice[], unread: number, urgent_unread: number }>('/notifications', { query: { page_size: 6 } })
    .then(n => { notices.value = n.items; unread.value = { unread: n.unread, urgent_unread: n.urgent_unread } })
    .catch(() => {})
  try {
    data.value = await api<Portfolio>('/portfolio')
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the HQ dashboard.')
  }
})
async function openNotice(n: Notice) {
  if (!n.read) {
    await api(`/notifications/${n.id}/read`, { method: 'POST' }).catch(() => {})
    n.read = true
    unread.value = await api('/notifications/count').catch(() => unread.value)
  }
  if (n.link?.startsWith('/complaints/') && n.property_id) await open(n.property_id, n.link)
  else if (n.link) await navigateTo(n.link)
}
// Hash destinations are rendered only after the portfolio data arrives.
watch([data, () => route.hash], ([portfolio, hash]) => {
  if (!portfolio) return
  if (hash === '#map') document.getElementById('map')?.scrollIntoView()
  else if (!hash) window.scrollTo(0, 0)
}, { flush: 'post' })

const rm = (v: string | number) => `RM ${Number(v).toLocaleString('en-MY', { minimumFractionDigits: 2 })}`
const filter = ref('all')
const categories = [
  { value: 'all', label: 'All properties' },
  { value: 'high', label: 'High-rise' },
  { value: 'landed', label: 'Landed' },
]
const landed = (r: Row) => ['semi_d', 'terrace'].includes(r.kind)
// FR-58: the cards follow the state chosen on the map.
const region = ref<string | null>(null)
const visible = computed(() => data.value?.properties.filter(r =>
  (filter.value === 'all' || (filter.value === 'landed' ? landed(r) : !landed(r)))
  && (!region.value || r.state === region.value)) ?? [])
const monthLabel = computed(() => data.value
  ? new Intl.DateTimeFormat('en-GB', { month: 'short', year: 'numeric' }).format(new Date(data.value.month + '-01T00:00:00'))
  : '')
const opening = ref(false)
const exporting = ref(false)
async function exportCsv() {  // FR-55: every property's figures for the monthly management meeting
  exporting.value = true
  try {
    const blob = await api<Blob>('/portfolio.csv', { responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `hunione-portfolio-${data.value?.month ?? 'report'}.csv`
    link.click()
    URL.revokeObjectURL(link.href)
  } catch (e) {
    error.value = errorMessage(e, 'Could not export the report.')
  } finally {
    exporting.value = false
  }
}
const reopen = (day: string | null) => day
  ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' }).format(new Date(day + 'T00:00:00')) : ''
async function open(r: Row | number, to: string = '/') {
  if (opening.value) return
  error.value = ''
  opening.value = true
  try {
    await property.select(typeof r === 'number' ? r : r.id, to as '/')
  } catch (e) {
    error.value = errorMessage(e, 'Could not open this property.')
    opening.value = false
    window.scrollTo(0, 0)
  }
}
</script>

<template>
  <section class="portfolio">
    <div class="page-head">
      <div>
        <p class="eyebrow">HQ Management · All properties</p>
        <h1>HQ Dashboard</h1>
      </div>
      <div class="head-actions">
        <button type="button" class="secondary" :disabled="!data || exporting" @click="exportCsv"><FlowIcon name="download" />Export CSV</button>
        <NuxtLink to="/properties" class="button"><FlowIcon name="building" />Manage properties</NuxtLink>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="!data && !error" class="hint" role="status">Loading the HQ dashboard…</p>

    <template v-if="data">
      <div class="metrics">
        <div class="card metric">
          <span class="metric-label"><FlowIcon name="building" />Properties</span>
          <strong>{{ data.properties.length }}</strong><span class="hint">{{ data.totals.units }} units and houses</span>
        </div>
        <div class="card metric">
          <span class="metric-label"><FlowIcon name="ticket" />Open tickets</span>
          <strong>{{ data.totals.open }}</strong>
          <span class="hint">{{ data.totals.overdue }} overdue</span>
        </div>
        <div class="card metric">
          <span class="metric-label"><FlowIcon name="siren" />Emergency</span>
          <strong :class="{ late: Number(data.totals.emergency) }">{{ data.totals.emergency }}</strong>
          <span class="hint">{{ data.totals.escalated }} escalated to HQ</span>
        </div>
        <div class="card metric">
          <span class="metric-label"><FlowIcon name="check" />Closed · 30 days</span>
          <strong>{{ data.totals.closed_30d }}</strong>
          <span class="hint">All properties</span>
        </div>
        <div class="card metric">
          <span class="metric-label"><FlowIcon name="door" />Offices closed today</span>
          <strong :class="{ holiday: Number(data.totals.offices_closed) }">{{ data.totals.offices_closed }}</strong>
          <span class="hint"><NuxtLink to="/holidays">Holiday calendar</NuxtLink></span>
        </div>
        <div class="card metric">
          <span class="metric-label"><FlowIcon name="wallet" />Fees outstanding</span>
          <strong class="money">{{ rm(data.totals.fees_outstanding_rm) }}</strong><span class="hint">{{ monthLabel }} · All properties</span>
        </div>
      </div>
      <div class="overview">
        <section id="map" class="card panel map-panel">
          <div class="map-title">
            <h2>Property map</h2>
            <span>Click a state, then a property</span>
          </div>
          <PropertyMap :properties="data.properties" :kinds="KINDS" :busy="opening" @open="open" @region="region = $event" />
        </section>
        <section class="card panel branch-news" aria-labelledby="news-title">
          <div class="news-head">
            <h2 id="news-title">Branch notifications</h2>
            <span v-if="unread.unread" class="badge" :class="{ urgent: unread.urgent_unread }">{{ unread.unread }} unread</span>
          </div>
          <p v-if="!notices.length" class="hint">Nothing from the branches yet. Emergencies, escalations, office
            holidays and announcements appear here.</p>
          <ul v-else>
            <li v-for="n in notices" :key="n.id">
              <button type="button" :class="{ unread: !n.read }" :disabled="opening" @click="openNotice(n)">
                <i :style="{ background: CATEGORY[n.category].colour }" />
                <span><strong>{{ n.title }}</strong><small>{{ CATEGORY[n.category].label }} · {{ relative(n.created_at) }}</small></span>
              </button>
            </li>
          </ul>
          <NuxtLink to="/notifications" class="all">View all notifications <FlowIcon name="forward" /></NuxtLink>
        </section>
      </div>
      <div class="page-head property-heading">
        <div class="heading-line">
          <h2>Managed properties</h2>
          <span v-if="region" class="state-chip"><FlowIcon name="pin" />{{ stateLabel(region) }} only</span>
        </div>
        <div role="group" aria-label="Property type" class="types">
          <button v-for="category in categories" :key="category.value" :aria-pressed="filter === category.value"
                  @click="filter = category.value">{{ category.label }}</button>
        </div>
      </div>
      <div v-if="visible.length" class="homes">
        <button v-for="r in visible" :key="r.id" type="button" class="home card" :disabled="opening"
                :aria-label="'Open ' + r.name + ' tickets'" @click="open(r)">
          <span class="scene" :class="r.kind">
            <span class="type">{{ KINDS[r.kind] ?? r.kind }}{{ r.active ? '' : ' · Inactive' }}</span>
            <span class="jump"><FlowIcon name="upRight" /></span>
            <strong><FlowIcon name="pin" />{{ r.name }}<small v-if="r.city || r.state">{{ [r.city, r.state && stateLabel(r.state)].filter(Boolean).join(', ') }}</small></strong>
          </span>
          <span class="figures">
            <span>{{ landed(r) ? 'Houses' : 'Units' }}<b>{{ r.units }}</b></span>
            <span>Open tickets<b>{{ r.open }}</b></span>
            <span v-if="r.office_closed">Office<b class="closed">Closed · back {{ reopen(r.reopens_on) }}</b></span>
            <span v-else>Closed · 30d<b>{{ r.closed_30d }}</b></span>
          </span>
        </button>
      </div>
      <p v-else class="card empty">No properties in this category{{ region ? ' in ' + stateLabel(region) : '' }}.</p>

    </template>
  </section>
</template>

<style scoped>
.portfolio .money { font-size: clamp(20px, 1.55vw, 26px); line-height: 1.45; }
.late { color: var(--red); font-weight: 500; }
.property-heading { margin: 4px 0 -5px; }
.property-heading h2 { font-size: 20px; }
.types { display: flex; flex-wrap: wrap; gap: 4px; }
.types button { color: var(--muted); min-height: 30px; font-weight: 500; font-size: 13.5px; background: transparent; padding: 4px 12px; }
.types button[aria-pressed=true], .types button:hover:not(:disabled) { background: var(--tint); color: var(--accent); }
.homes { display: grid; gap: var(--gap); grid-template-columns: repeat(3,minmax(0,1fr)); }
.home { padding: 0; overflow: hidden; text-align: left; display: block; color: var(--ink); font-weight: 500; }
.home:hover:not(:disabled) { background: white; border-color: var(--gold-line); box-shadow: 0 6px 20px #352c1e16; }
.scene {
  position: relative; min-height: 132px; display: flex; align-items: end; padding: 54px 16px 14px;
  color: white; isolation: isolate; overflow: hidden; background: #344353;
}
.scene::before {
  content: ''; position: absolute; z-index: -1;
  background: url('~/assets/properties.webp') center 0% / 100% auto;
  top: 50%; left: 50%; transform: translate(-50%,-50%); width: max(100%, 304px); aspect-ratio: 2.04;
}
.scene::after { content: ''; position: absolute; inset: 0; z-index: -1; background: linear-gradient(transparent 27%, #101c2baa 100%); }
.scene.semi_d::before { background-position-y: 50%; }
.scene.terrace::before { background-position-y: 100%; }
.scene strong { display: flex; align-items: center; gap: 6px; font-size: 18px; letter-spacing: -.02em; text-shadow: 0 1px 6px #101c2b99; }
.scene strong .icon { color: var(--gold); }
.scene strong { flex-wrap: wrap; row-gap: 0; }
.scene strong small { flex-basis: 100%; padding-left: 24px; font-size: 13.5px; font-weight: 500; letter-spacing: 0; opacity: .92; }
.scene .type, .jump { position: absolute; top: 12px; color: var(--ink); background: #fffffff0; }
.scene .type { font-size: 13.5px; padding: 4px 9px; left: 12px; border-radius: 6px; font-weight: 500; }
.jump { display: grid; place-items: center; width: 27px; height: 27px; right: 12px; border-radius: 50%; }
.jump .icon { width: 16px; }
.home:hover .jump { color: var(--accent); background: var(--tint); }
.figures { display: flex; justify-content: space-between; padding: 12px 16px; margin: 0; gap: 6px; color: var(--muted); font-size: 13.5px; }
.figures b { display: block; margin-top: 3px; color: var(--ink); font-size: 16px; }
@container workspace (max-width: 915px) {
  .homes { grid-template-columns: repeat(2, minmax(0,1fr)); }
}
@container workspace (max-width: 625px) {
  .homes { grid-template-columns: minmax(0,1fr); }
  .metric .hint { font-size: 13.5px; }
  .metric .metric-label { display: grid; }
  .metric .money { font-size: 18px; }
  .scene { min-height: 145px; }
}
@media (max-width: 710px) {
  table { min-width: 0; }
  tr.help { box-shadow: inset 3px 0 0 var(--red); }
  }
.head-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.overview { display: grid; grid-template-columns: minmax(0, 2.35fr) minmax(265px, 1fr); gap: var(--gap); }
.panel { padding: 16px; display: grid; gap: 10px; align-content: start; }
.panel > * { margin: 0; min-width: 0; }
.map-panel { padding: 12px 12px 5px; }
.map-title { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 3px; margin: 3px 5px; }
.map-title span { font-size: 13.5px; color: var(--muted); }
.panel h2 { font-size: 17px; margin: 0; }
#map { scroll-margin-top: 8px; }
@container workspace (max-width: 835px) {
  .overview { grid-template-columns: minmax(0, 1fr); }
}
.holiday { color: #2f6fd6; }
/* Six HQ figures: one row on wide screens, then 3 + 3, then 2 + 2 + 2. */
.portfolio .metrics { grid-template-columns: repeat(6, minmax(0, 1fr)); }
.portfolio .metrics .metric, .portfolio .metrics .metric:nth-child(n+4) { grid-column: auto; }
@container workspace (max-width: 1180px) { .portfolio .metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@container workspace (max-width: 560px) { .portfolio .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.closed { color: #2f6fd6; }
.metric .hint a { color: inherit; }
.branch-news { padding: var(--space); gap: 12px; grid-template-rows: auto 1fr auto; }
.news-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.badge { white-space: nowrap; font-size: 14px; font-weight: 500; padding: 3px 10px; border-radius: 20px; background: var(--accent); color: white; }
.badge.urgent { background: #d92d3a; }
.branch-news ul { list-style: none; padding: 0; margin: 0; display: grid; align-content: start; }
.branch-news li + li { border-top: 1px solid var(--line); }
.branch-news li button {
  width: 100%; display: flex; gap: 11px; align-items: flex-start; justify-content: flex-start; text-align: left;
  background: none; color: var(--muted); padding: 11px 4px; border-radius: 10px; font-weight: 500; font-size: 15px;
}
.branch-news li button.unread { color: var(--ink); }
.branch-news li button strong { font-weight: 500; }
.branch-news li button.unread strong { font-weight: 600; }
.branch-news li button:hover:not(:disabled) { background: var(--soft); }
.branch-news i { flex: none; width: 10px; height: 10px; border-radius: 50%; margin-top: 7px; }
.branch-news strong, .branch-news small { display: block; }
.branch-news small { font-size: 14px; color: var(--muted); margin-top: 2px; font-weight: 450; }
.all { display: inline-flex; align-items: center; gap: 6px; font-weight: 500; font-size: 15px; justify-self: start; }
.all .icon { width: 16px; }
.heading-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.state-chip { display: inline-flex; align-items: center; gap: 5px; padding: 3px 11px 3px 8px; border-radius: 20px; background: var(--tint); color: var(--accent); font-size: 14px; font-weight: 500; }
.state-chip .icon { width: 14px; height: 14px; color: var(--gold-line); }
</style>
