<script setup lang="ts">
// Facility bookings as a calendar (Day 11): Month, Week and Day views, one colour per facility, waiting requests with a
// dashed outline, maintenance closures hatched. Clicking a booking shows its details (and Confirm for a waiting one).
// All times are Malaysia time (UTC+8, no daylight saving). The tables on the page stay as the full text list.
export interface CalendarBooking {
  id: number, ref: string, facility: string, unit_no: string, starts_at: string, ends_at: string, status: string
  guests: number | null, payment: string, source: string, request_text: string | null, request_text_en: string | null
}
export interface CalendarClosure { id: number, facility: string, starts_at: string, ends_at: string, reason: string }

const props = defineProps<{
  bookings: CalendarBooking[], closures: CalendarClosure[]
  facilities: { id: number, name: string, opens_at: string, closes_at: string }[], busy?: boolean
}>()
const emit = defineEmits<{ confirm: [booking: CalendarBooking] }>()

const STATUS: Record<string, string> = { requested: 'Waiting', confirmed: 'Confirmed', rejected: 'Rejected', cancelled: 'Cancelled' }
const PAYMENT: Record<string, string> = { free: 'Free', unpaid: 'Not paid', receipt_sent: 'Receipt sent', paid: 'Paid' }
// Keep each facility the same colour across months and filters.
const PALETTE = ['#a7e9c0', '#9fe0ec', '#c9cefb', '#f0cdf9', '#fbd8a3', '#b8d8fd', '#f7c6c6', '#d5eba9']
const OTHER = '#dfe6e3'
const colour = (name: string) => {
  const i = props.facilities.findIndex(f => f.name === name)
  return i >= 0 ? PALETTE[i % PALETTE.length]! : OTHER
}

// --- Malaysia-time dates: a Date whose UTC fields are the Malaysian wall clock ---
const MYT = 8 * 3600e3
const DAY = 864e5
const local = (iso: string | number) => new Date((typeof iso === 'number' ? iso : Date.parse(iso)) + MYT)
const midnight = (d: Date) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()))
const addDays = (d: Date, n: number) => new Date(d.getTime() + n * DAY)
const key = (d: Date) => d.toISOString().slice(0, 10)
const minutes = (d: Date) => d.getUTCHours() * 60 + d.getUTCMinutes()
const weekStart = (d: Date) => addDays(d, -((d.getUTCDay() + 6) % 7)) // Monday
const fmt = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { ...o, timeZone: 'UTC' })
const F = { month: fmt({ month: 'long', year: 'numeric' }), dow: fmt({ weekday: 'short' }), long: fmt({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) }
const hhmm = (d: Date) => `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`

const now = ref(Date.now())
const today = computed(() => midnight(local(now.value)))
const cursor = ref(midnight(local(Date.now())))
const view = ref<'month' | 'week' | 'day'>('week')
const showCancelled = ref(false)

const facility = ref('')
const monthCells = computed(() => {
  const first = new Date(Date.UTC(cursor.value.getUTCFullYear(), cursor.value.getUTCMonth(), 1))
  return Array.from({ length: 42 }, (_, i) => addDays(weekStart(first), i))
})
// Keep the calendar independent of the two action tables, which only load upcoming bookings.
const api = useApi()
const start = computed(() => key(monthCells.value[0]!))
const schedule = shallowRef<{ bookings: CalendarBooking[], closures: CalendarClosure[] }>()
const loading = ref(false)
const failed = ref(false)
let request = 0
async function refresh() {
  const id = ++request
  loading.value = true
  failed.value = false
  schedule.value = undefined
  try {
    const data = await api<{ bookings: CalendarBooking[], closures: CalendarClosure[] }>('/bookings/schedule', {
      query: { start: start.value }, retry: 0,
    })
    if (id === request) schedule.value = data
  } catch {
    if (id === request) failed.value = true
  } finally {
    if (id === request) loading.value = false
  }
}
watch([start, () => props.bookings, () => props.closures], refresh, { immediate: true })

interface Item {
  id: string, kind: 'booking' | 'closure', facility: string, start: Date, end: Date, title: string, status: string
  booking?: CalendarBooking, reason?: string
}
interface Slot extends Item { from: number, to: number, lane: number, lanes: number }
const items = computed<Item[]>(() => [
  ...(schedule.value?.bookings ?? props.bookings)
    .filter(b => showCancelled.value || ['requested', 'confirmed'].includes(b.status)).map(b => ({
      id: 'b' + b.id, kind: 'booking' as const, facility: b.facility, start: local(b.starts_at), end: local(b.ends_at),
      title: b.facility, status: b.status, booking: b })),
  ...(schedule.value?.closures ?? props.closures).map(c => ({
    id: 'c' + c.id, kind: 'closure' as const, facility: c.facility, start: local(c.starts_at), end: local(c.ends_at),
    title: `Closed · ${c.facility}`, status: 'closed', reason: c.reason })),
].filter(i => !facility.value || i.facility === facility.value).sort((a, b) => +a.start - +b.start))

// Clip overnight entries to each visible day, excluding the day after a midnight finish.
const counts = computed(() => {
  const out: Record<string, Item[]> = {}
  const first = monthCells.value[0]!, last = monthCells.value[41]!
  for (const i of items.value) {
    for (let d = i.start < first ? first : midnight(i.start); d < i.end && d <= last; d = addDays(d, 1)) {
      (out[key(d)] ??= []).push(i)
    }
  }
  return out
})
const days = computed(() => view.value === 'day' ? [cursor.value]
  : Array.from({ length: 7 }, (_, i) => addDays(weekStart(cursor.value), i)))
// Side-by-side lanes when bookings overlap on the same day
const byDay = computed(() => {
  const out: Record<string, Slot[]> = {}
  for (const day of days.value) {
    const list = (counts.value[key(day)] ?? []).map(i => ({
      ...i, from: Math.max(0, (+i.start - +day) / 60000), to: Math.min(1440, (+i.end - +day) / 60000),
      lane: 0, lanes: 1,
    }))
    let cluster: Slot[] = [], ends: number[] = [], clusterEnd = 0
    const close = () => { for (const c of cluster) c.lanes = ends.length; cluster = []; ends = [] }
    for (const item of list) {
      if (item.start.getTime() >= clusterEnd) close()
      let lane = ends.findIndex(e => e <= item.start.getTime())
      if (lane < 0) { lane = ends.length; ends.push(0) }
      ends[lane] = item.end.getTime()
      item.lane = lane
      cluster.push(item)
      clusterEnd = Math.max(clusterEnd, item.end.getTime())
    }
    close()
    out[key(day)] = list
  }
  return out
})
// The grid covers the facilities' opening hours (and any booking outside them)
const range = computed(() => {
  const toMin = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
  let from = Math.min(...props.facilities.map(f => toMin(f.opens_at)), 8 * 60)
  let to = Math.max(...props.facilities.map(f => toMin(f.closes_at || '22:00')), 18 * 60)
  for (const list of Object.values(byDay.value)) for (const i of list) {
    from = Math.min(from, i.from); to = Math.max(to, i.to)
  }
  return { from: Math.floor(from / 60) * 60, to: Math.min(Math.ceil(to / 60) * 60, 24 * 60) }
})
const HOUR = 84
const hours = computed(() => Array.from({ length: (range.value.to - range.value.from) / 60 }, (_, i) => range.value.from / 60 + i))
const place = (i: Slot) => {
  const top = (i.from - range.value.from) / 60 * HOUR
  return { top: `${top}px`, height: `${Math.max((i.to - i.from) / 60 * HOUR - 5, 20)}px`,
    left: `calc(${(i.lane / i.lanes) * 100}% + 3px)`, width: `calc(${100 / i.lanes}% - 6px)`,
    '--fill': i.kind === 'closure' ? '#e6ebe9' : colour(i.facility) }
}
// Open near the first slot so evening and early morning reservations are easy to find.
const scroller = ref<HTMLElement>()
const firstHour = computed(() => {
  const slots = Object.values(byDay.value).flat()
  if (!slots.length) return 8
  const timed = slots.filter(i => i.from > 0 || i.to < 1440)
  const earliest = (timed.length ? timed : slots).reduce((a, b) => Math.min(a, b.from), 1440)
  return Math.floor(earliest / 60)
})
// Each simultaneous booking needs enough room for its time and a readable title.
const columns = computed(() => '60px ' + days.value.map(d => {
  const lanes = byDay.value[key(d)]!.reduce((max, i) => Math.max(max, i.lanes), 1)
  return 'minmax(' + Math.max(100, lanes * 90) + 'px, 1fr)'
}).join(' '))
function positionGrid() {
  if (!scroller.value) return
  scroller.value.scrollTop = Math.max(0, (firstHour.value - range.value.from / 60) * HOUR - 8)
  const selected = scroller.value.querySelector<HTMLElement>('.day-head.picked')
  scroller.value.scrollLeft = selected ? selected.offsetLeft - scroller.value.clientWidth / 2 + selected.offsetWidth / 2 : 0
}
watch([view, cursor, columns, () => range.value.from, firstHour], positionGrid, { flush: 'post' })
onMounted(() => {
  if (window.matchMedia('(max-width: 640px)').matches) view.value = 'day'
  positionGrid()
})
const nowLine = computed(() => {
  const m = minutes(local(now.value))
  return m >= range.value.from && m <= range.value.to ? `${(m - range.value.from) / 60 * HOUR}px` : null
})

// --- Month view and the small calendar ---
const inMonth = (d: Date) => d.getUTCMonth() === cursor.value.getUTCMonth()

const title = computed(() => {
  if (view.value === 'day') return fmt({ day: 'numeric', month: 'short', year: 'numeric' }).format(cursor.value)
  if (view.value === 'month') return F.month.format(cursor.value)
  const a = days.value[0]!, b = days.value[6]!
  return a.getUTCMonth() === b.getUTCMonth() ? F.month.format(a)
    : `${fmt({ month: 'short' }).format(a)} – ${fmt({ month: 'short', year: 'numeric' }).format(b)}`
})
function move(step: number) {
  const c = cursor.value
  cursor.value = view.value === 'month' ? new Date(Date.UTC(c.getUTCFullYear(), c.getUTCMonth() + step, 1))
    : addDays(c, step * (view.value === 'week' ? 7 : 1))
}
function goTo(d: Date, to?: 'day') {
  cursor.value = d
  if (to) view.value = to
}
const main = ref<HTMLElement>()
function pickDate(d: Date) {
  goTo(d, view.value === 'month' ? 'day' : undefined)
  if (main.value && main.value.getBoundingClientRect().top < 0) main.value.scrollIntoView({ block: 'start' })
}
function moveMini(step: number) {
  const c = cursor.value
  goTo(new Date(Date.UTC(c.getUTCFullYear(), c.getUTCMonth() + step, 1)))
}

// The next booking stays visible when browsing a previous month.
const next = computed(() => [...props.bookings, ...(schedule.value?.bookings ?? [])]
  .filter(b => ['confirmed', 'requested'].includes(b.status) && local(b.ends_at) > local(now.value)
    && (!facility.value || b.facility === facility.value))
  .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at))[0])
async function openNext() {
  const b = next.value
  if (!b) return
  goTo(midnight(local(b.starts_at)), 'day')
  await nextTick()
  const slot = scroller.value?.querySelector<HTMLElement>('[data-booking="' + b.id + '"]')
  slot?.focus({ preventScroll: true })
  slot?.scrollIntoView({ block: 'center', inline: 'nearest' })
}
const nextTime = computed(() => {
  if (!next.value) return ''
  const d = local(next.value.starts_at)
  return (key(d) === key(today.value) ? 'Today' : fmt({ day: 'numeric', month: 'short' }).format(d)) + ' · ' + hhmm(d)
})
const visibleRange = computed(() => view.value === 'month'
  ? [new Date(Date.UTC(cursor.value.getUTCFullYear(), cursor.value.getUTCMonth(), 1)), new Date(Date.UTC(cursor.value.getUTCFullYear(), cursor.value.getUTCMonth() + 1, 1))]
  : [days.value[0]!, addDays(days.value[days.value.length - 1]!, 1)])
const breakdown = computed(() => {
  const [a, b] = visibleRange.value
  const tally: Record<string, number> = Object.create(null)
  for (const i of items.value) if (i.kind === 'booking' && i.end > a! && i.start < b!) tally[i.facility] = (tally[i.facility] ?? 0) + 1
  const most = Math.max(1, ...Object.values(tally))
  return Object.entries(tally).sort((x, y) => y[1] - x[1]).map(([name, n]) => ({ name, n, pct: n / most * 100 }))
})
const periodLabel = computed(() => ({ month: 'This month', week: 'This week', day: 'This day' })[view.value])

// Native dialog handles focus, Escape and keyboard navigation. Anchor it to the event on wide screens.
const open = ref<Item | null>(null)
const popEl = ref<HTMLDialogElement>()
const listed = computed(() => props.bookings.some(b => b.id === open.value?.booking?.id))
async function show(i: Item, event: MouseEvent) {
  const anchor = (event.currentTarget as HTMLElement).getBoundingClientRect()
  open.value = i
  await nextTick()
  const dialog = popEl.value!
  dialog.style.cssText = ''
  dialog.showModal()
  const { width, height } = dialog.getBoundingClientRect()
  if (window.innerWidth < 720) return
  const x = anchor.right + 10 + width <= window.innerWidth - 12 ? anchor.right + 10 : anchor.left - width - 10
  if (x >= 12 && x + width <= window.innerWidth - 12) {
    dialog.style.margin = '0'
    dialog.style.left = x + 'px'
    dialog.style.top = Math.max(12, Math.min(anchor.top, window.innerHeight - height - 12)) + 'px'
  }
}
function findRow() {
  const row = document.getElementById('booking-' + open.value?.booking?.id)
  popEl.value?.close()
  row?.focus({ preventScroll: true })
  row?.scrollIntoView({ block: 'center' })
}
let clock: ReturnType<typeof setInterval>
onMounted(() => { clock = setInterval(() => { now.value = Date.now() }, 60000) })
onBeforeUnmount(() => clearInterval(clock))
const label = (i: Item) => `${i.title}, ${hhmm(i.start)} to ${hhmm(i.end)}`
  + (i.booking ? `, unit ${i.booking.unit_no}, ${STATUS[i.status] ?? i.status}` : `, ${i.reason}`)
</script>

<template>
  <section class="booking-calendar" aria-label="Facility booking calendar">
    <aside class="side card">
      <div class="next">
        <p class="eyebrow-label">Next booking</p>
        <button v-if="next" type="button" class="next-card" @click="openNext">
          <span class="swatch" :style="{ background: colour(next.facility) }"><FlowIcon name="calendar" /></span>
          <span><strong>{{ next.facility }}</strong><small>{{ nextTime }}</small></span>
          <FlowIcon name="right" />
        </button>
        <p v-else class="hint">Nothing coming up.</p>
      </div>
      <div class="mini">
        <div class="mini-head">
          <strong>{{ F.month.format(cursor) }}</strong>
          <span>
            <button type="button" class="round" aria-label="Previous month in date picker" @click="moveMini(-1)"><FlowIcon name="left" /></button>
            <button type="button" class="round" aria-label="Next month in date picker" @click="moveMini(1)"><FlowIcon name="right" /></button>
          </span>
        </div>
        <div class="mini-grid" role="group" :aria-label="F.month.format(cursor)">
          <span v-for="(d, n) in ['M', 'T', 'W', 'T', 'F', 'S', 'S']" :key="n" class="dow" aria-hidden="true">{{ d }}</span>
          <button v-for="d in monthCells" :key="key(d)" type="button" class="mini-day"
                  :class="{ out: d.getUTCMonth() !== cursor.getUTCMonth(), today: key(d) === key(today), picked: key(d) === key(cursor), weekend: d.getUTCDay() % 6 === 0 }"
                  :aria-label="F.long.format(d) + (counts[key(d)]?.length ? `, ${counts[key(d)]!.length} on the calendar` : '')"
                  :aria-pressed="key(d) === key(cursor)" @click="pickDate(d)">
            {{ d.getUTCDate() }}<i v-if="counts[key(d)]?.length" />
          </button>
        </div>
      </div>
      <div class="breakdown">
        <p class="eyebrow-label">{{ periodLabel }} by facility</p>
        <ul v-if="breakdown.length">
          <li v-for="f in breakdown" :key="f.name">
            <span class="dot" :style="{ background: colour(f.name) }" />
            <span class="name">{{ f.name }}</span>
            <span class="bar"><span :style="{ width: f.pct + '%', background: colour(f.name) }" /></span>
            <b>{{ f.n }}</b>
          </li>
        </ul>
        <p v-else class="hint">No bookings in this period.</p>
      </div>
    </aside>

    <div ref="main" class="main card">
      <header class="cal-head">
        <h2 aria-live="polite">{{ title }}</h2>
        <div class="views" role="group" aria-label="Calendar view">
          <button v-for="v in (['month', 'week', 'day'] as const)" :key="v" type="button" :aria-pressed="view === v" @click="view = v">
            {{ v[0]!.toUpperCase() + v.slice(1) }}
          </button>
        </div>
        <div class="nav">
          <button type="button" class="round" :aria-label="`Previous ${view}`" @click="move(-1)"><FlowIcon name="left" /></button>
          <button type="button" class="today-btn" @click="goTo(today)">Today</button>
          <button type="button" class="round" :aria-label="`Next ${view}`" @click="move(1)"><FlowIcon name="right" /></button>
        </div>
      </header>

      <div class="options">
        <select v-model="facility" aria-label="Filter calendar by facility">
          <option value="">All facilities</option>
          <option v-for="f in facilities" :key="f.id" :value="f.name">{{ f.name }}</option>
        </select>
        <span class="key"><i class="waiting-key" />Waiting</span>
        <span class="key"><i class="closure" />Closed</span>
        <label class="cancelled"><input v-model="showCancelled" type="checkbox"> Show cancelled and rejected</label>
      </div>
      <p v-if="failed" role="status" class="notice">
        Calendar unavailable. Showing only the records in the lists.
        <button type="button" class="secondary" @click="refresh">Retry</button>
      </p>

      <!-- Month -->
      <div v-if="view === 'month'" class="month">
        <span v-for="d in ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']" :key="d" class="dow">{{ d }}</span>
        <div v-for="d in monthCells" :key="key(d)" class="cell" :class="{ out: !inMonth(d), today: key(d) === key(today) }">
          <button type="button" class="date" :aria-label="'Open ' + F.long.format(d)" @click="goTo(d, 'day')">{{ d.getUTCDate() }}</button>
          <button v-for="i in (counts[key(d)] ?? []).slice(0, 3)" :key="i.id" type="button" class="chip event"
                  :class="[i.kind, i.status]" :style="{ '--fill': i.kind === 'closure' ? '#e6ebe9' : colour(i.facility) }"
                  :aria-label="label(i)" :title="label(i)" @click="show(i, $event)">
            <b>{{ i.start < d ? '00:00' : hhmm(i.start) }}</b> {{ i.kind === 'closure' ? 'Closed' : i.facility }}
          </button>
          <button v-if="(counts[key(d)]?.length ?? 0) > 3" type="button" class="more" @click="goTo(d, 'day')">
            +{{ counts[key(d)]!.length - 3 }} more
          </button>
        </div>
      </div>

      <!-- Week and Day -->
      <div v-else ref="scroller" class="scroller" :aria-busy="loading" tabindex="0" aria-label="Booking times in Malaysia">
        <div class="grid" :class="view" :style="{ gridTemplateColumns: columns }">
          <div class="corner" title="Malaysia time (UTC+8)">GMT+8</div>
          <button v-for="d in days" :key="key(d)" type="button" class="day-head" :class="{ today: key(d) === key(today), picked: key(d) === key(cursor) }"
                  :aria-label="'Open ' + F.long.format(d)" @click="goTo(d, 'day')">
            <b>{{ d.getUTCDate() }}</b> {{ F.dow.format(d).toUpperCase() }}
          </button>
          <div class="times">
            <span v-for="h in hours" :key="h" :style="{ height: HOUR + 'px' }">{{ String(h).padStart(2, '0') }}:00</span>
          </div>
          <div v-for="d in days" :key="'col' + key(d)" class="column" :style="{ height: hours.length * HOUR + 'px' }">
            <span v-for="h in hours" :key="h" class="line" :style="{ top: (h * 60 - range.from) / 60 * HOUR + 'px' }" />
            <span v-if="nowLine && key(d) === key(today)" class="now" :style="{ top: nowLine }" />
            <button v-for="i in byDay[key(d)]" :key="i.id" type="button" class="event" :class="[i.kind, i.status, { short: i.to - i.from < 55, narrow: i.lanes > 1 }]"
                    :style="place(i)" :data-booking="i.booking?.id" :aria-label="label(i)" :title="label(i)" @click="show(i, $event)">
              <span class="when">{{ i.start < d ? '00:00' : hhmm(i.start) }}–{{ i.to === 1440 ? '24:00' : hhmm(i.end) }}</span>
              <strong>{{ i.title }}</strong>
              <span v-if="i.booking" class="who"><FlowIcon name="door" />{{ i.booking.unit_no }}<template v-if="i.booking.guests && view === 'day'"> · {{ i.booking.guests }} people</template></span>
              <span v-else class="who">{{ i.reason }}</span>
              <span v-if="i.status === 'requested'" class="tag">Waiting</span>
            </button>
          </div>
        </div>
        <p v-if="!loading && !Object.values(byDay).some(l => l.length)" class="hint empty-week">No bookings {{ view === 'day' ? 'for this day' : 'this week' }}.</p>
      </div>
    </div>

    <dialog v-if="open" ref="popEl" class="pop" :aria-label="open.title" @close="open = null"
            @click.self="popEl?.close()">
      <div class="pop-content">
        <div class="pop-head">
          <h3>{{ open.booking ? open.booking.ref : 'Maintenance closure' }}</h3>
          <button type="button" class="round" aria-label="Close details" @click="popEl?.close()"><FlowIcon name="x" /></button>
        </div>
        <p class="field"><span class="swatch small" :style="{ background: open.kind === 'closure' ? '#e6ebe9' : colour(open.facility) }" />{{ open.facility }}</p>
        <p class="field"><FlowIcon name="calendar" />{{ F.long.format(open.start) }}<template v-if="key(open.start) !== key(open.end)"> – {{ F.long.format(open.end) }}</template></p>
        <div class="pair">
          <p class="field"><FlowIcon name="clock" />{{ hhmm(open.start) }}</p>
          <p class="field"><FlowIcon name="clock" />{{ hhmm(open.end) }}</p>
        </div>
        <template v-if="open.booking">
          <p class="field"><FlowIcon name="door" />Unit {{ open.booking.unit_no }}<template v-if="open.booking.guests"> · {{ open.booking.guests }} people</template></p>
          <div class="tags">
            <span class="pill" :class="open.status">{{ STATUS[open.status] ?? open.status }}</span>
            <span class="pill">{{ PAYMENT[open.booking.payment] ?? open.booking.payment }}</span>
            <span v-if="open.booking.source === 'agent'" class="pill ai">AI assistant</span>
          </div>
          <p v-if="open.booking.request_text" class="asked">“{{ open.booking.request_text_en ?? open.booking.request_text }}”</p>
          <button v-if="open.status === 'requested' && open.end > local(now)" type="button" class="confirm" :disabled="busy"
                  @click="emit('confirm', open.booking); popEl?.close()">Confirm booking</button>
          <button v-if="listed" type="button" class="secondary" @click="findRow">View in list <FlowIcon name="right" /></button>
        </template>
        <p v-else class="field"><FlowIcon name="wrench" />{{ open.reason }}</p>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.booking-calendar { display: grid; grid-template-columns: 262px minmax(0, 1fr); gap: 12px; align-items: start; min-width: 0; scroll-margin-top: calc(var(--bar, 70px) + 12px); }
.card { padding: 18px; min-width: 0; }
.card > * + * { margin-top: 0; }
.round { width: 34px; height: 34px; min-height: 34px; padding: 0; border-radius: 50%; background: var(--soft); color: var(--ink); border: 0; }
.round:hover:not(:disabled) { background: var(--tint); color: var(--accent); }
.round .icon { width: 16px; }
.eyebrow-label { font-size: 14px; font-weight: 500; margin-bottom: 8px; }

/* Side panel */
.side { display: grid; gap: 18px; background: #fbfdfc; }
.side > div + div { border-top: 1px solid var(--line); padding-top: 16px; }
.mini-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.mini-head span { display: flex; gap: 6px; }
.mini-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; text-align: center; }
.dow { font-size: 13.5px; color: var(--muted); padding: 4px 0; }
.mini-day { position: relative; height: 34px; min-height: 0; padding: 0; border-radius: 50%; background: transparent; color: var(--ink); font-weight: 500; font-size: 14px; border: 0; }
.mini-day:hover:not(:disabled) { background: var(--soft); color: var(--accent); }
.mini-day.weekend { color: #c2410c; }
.mini-day.out { color: #a9b6b1; }
.mini-day.today { box-shadow: inset 0 0 0 1.5px var(--accent); }
.mini-day.picked { background: var(--ink); color: white; }
.mini-day i { position: absolute; bottom: 3px; left: 50%; width: 4px; height: 4px; margin-left: -2px; border-radius: 50%; background: var(--accent); }
.mini-day.picked i { background: white; }
.next-card { display: flex; width: 100%; align-items: center; gap: 10px; text-align: left; background: var(--panel); border: 1px solid var(--line); color: var(--ink); padding: 10px; border-radius: 12px; }
.next-card:hover:not(:disabled) { background: var(--soft); }
.next-card span:nth-child(2) { display: grid; flex: 1; min-width: 0; }
.next-card strong { font-size: 14px; }
.next-card small { color: var(--muted); font-weight: 450; font-size: 13.5px; }
.next-card > .icon { width: 14px; color: var(--muted); }
.next-card strong { overflow-wrap: anywhere; }
.swatch { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 9px; flex: none; color: var(--ink); }
.swatch .icon { width: 17px; }
.swatch.small { width: 14px; height: 14px; border-radius: 4px; }
.breakdown ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; font-size: 14px; }
.breakdown li { display: grid; grid-template-columns: 10px minmax(0, 1fr) 48px 22px; align-items: center; gap: 8px; }
.breakdown .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dot { width: 9px; height: 9px; border-radius: 50%; box-shadow: 0 0 0 1px #0002; }
.bar { height: 6px; border-radius: 6px; background: var(--soft); overflow: hidden; }
.bar span { display: block; height: 100%; border-radius: 6px; filter: saturate(1.6) brightness(.85); }
.breakdown b { text-align: right; }

/* Header */
.main { padding: 0; overflow: hidden; scroll-margin-top: calc(var(--bar, 70px) + 12px); }
.cal-head { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 18px 20px; border-bottom: 1px solid var(--line); }
.cal-head h2 { font-size: clamp(19px, 2cqi, 25px); font-weight: 500; margin-right: auto; }
.views { display: flex; background: var(--soft); border-radius: 12px; padding: 4px; }
.views button { background: transparent; color: var(--muted); min-height: 32px; padding: 4px 16px; border-radius: 9px; font-weight: 500; border: 0; }
.views button[aria-pressed=true] { background: var(--panel); color: var(--ink); box-shadow: 0 1px 4px #12302418; }
.views button:hover:not(:disabled) { background: var(--panel); color: var(--accent); }
.nav { display: flex; align-items: center; gap: 6px; margin-left: auto; }
.options { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; padding: 12px 20px 6px; }
.options select { background-color: var(--soft); border: 0; min-height: 34px; max-width: min(100%, 220px); font-size: 14px; font-weight: 500; padding: 6px 10px; }
.key { display: inline-flex; gap: 6px; align-items: center; font-size: 13.5px; color: var(--muted); }
.key i { width: 15px; height: 13px; border-radius: 4px; border: 1px solid var(--field); }
.key .waiting-key { border: 1.5px dashed #994812; background: #fff5dd; }
.notice { font-size: 14px; padding: 6px 20px; color: var(--amber); }
.notice button { padding: 4px 10px; min-height: 30px; }
.options .cancelled { margin-left: auto; }
.options input[type=checkbox] { width: 15px; height: 15px; min-height: 0; margin: 0; }
.today-btn { background: var(--panel); color: var(--ink); border: 1px solid var(--line); min-height: 34px; padding: 4px 16px; border-radius: 10px; }
.today-btn:hover:not(:disabled) { background: var(--tint); color: var(--accent); }
.cancelled { display: flex; align-items: center; gap: 6px; font-size: 13.5px; color: var(--muted); font-weight: 500; margin-right: 6px; }

/* Week and Day grid */
.scroller { overflow: auto; height: clamp(458px, 60vh, 570px); position: relative; scrollbar-width: thin; scroll-padding: 64px 0 10px 60px; }
.grid { display: grid; padding: 0 14px 14px 0; gap: 0; }
.corner, .day-head { position: sticky; top: 0; z-index: 3; background: var(--panel); }
.corner { left: 0; z-index: 4; font-size: 13.5px; color: var(--muted); text-align: center; padding-top: 20px; margin-bottom: 9px; }
.day-head { margin: 0 3px; justify-content: flex-start; gap: 6px; white-space: nowrap; min-height: 0; background: var(--soft); color: var(--ink); border: 0; border-radius: 10px; font-size: 13.5px; font-weight: 500; padding: 7px 10px; top: 9px; margin-block: 9px 14px; box-shadow: 0 0 0 6px white, 0 -10px white; }
.day-head b { font-size: 16px; }
.day-head.today { outline: 1.5px solid var(--accent); outline-offset: -1.5px; background: var(--panel); color: var(--accent); }
.day-head.picked, .day-head:hover:not(:disabled) { background: var(--tint); color: var(--accent); }
.times { grid-column: 1; display: grid; position: sticky; left: 0; background: var(--panel); z-index: 2; }
.times span { font-size: 14px; color: var(--muted); text-align: center; transform: translateY(-7px); }
.column { position: relative; }
.line { position: absolute; left: 0; right: 0; border-top: 1px solid #e6eeeb; }
.now { position: absolute; left: 0; right: 0; height: 2px; background: var(--red); z-index: 2; }
.now::before { content: ''; position: absolute; left: -4px; top: -3px; width: 8px; height: 8px; border-radius: 50%; background: var(--red); }
.event {
  position: absolute; display: flex; flex-direction: column; align-items: flex-start; justify-content: flex-start; gap: 2px;
  padding: 7px; border-radius: 10px; background: var(--fill); color: var(--ink); border: 0; text-align: left;
  font-size: 13.5px; font-weight: 450; line-height: 1.3; overflow: hidden; min-height: 0; z-index: 1; box-shadow: 0 0 0 2px var(--panel);
}
.event:hover:not(:disabled) { background: var(--fill); filter: brightness(.96); z-index: 2; }
.event strong { font-size: 14px; font-weight: 500; }
.event .when { font-size: 14px; color: #2a433c; font-weight: 500; }
.event .who { margin-top: auto; display: flex; align-items: center; gap: 4px; font-size: 14px; }
.event .who .icon { width: 12px; height: 12px; }
.event .tag { margin-top: auto; font-size: 13px; font-weight: 500; background: #fff9; color: #8a3b00; border-radius: 6px; padding: 1px 6px; }
.event.requested { border: 1.5px dashed #994812; }
.event.requested .who, .event.short .who, .event.short .tag { display: none; }
.event.short { padding-block: 2px; gap: 0; }
.event.short strong, .event.narrow strong { width: 100%; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
.event.narrow { padding-inline: 4px; }
.event.narrow .when, .event.narrow .who { max-width: 100%; overflow: hidden; white-space: nowrap; }
.event.narrow .tag { font-size: 13px; padding-inline: 2px; }
.event:focus-visible { z-index: 2; outline: 2px solid var(--accent); outline-offset: 0; }
.event:is(.cancelled, .rejected), .event:is(.cancelled, .rejected):hover:not(:disabled) { background: #eef1ef; color: var(--muted); }
.event:is(.cancelled, .rejected) strong, .chip:is(.cancelled, .rejected) { text-decoration: line-through; }
.closure, .event.closure:hover:not(:disabled) { background: repeating-linear-gradient(135deg, #e6ebe9 0 8px, #f3f6f4 8px 16px); color: #3f524b; }
.empty-week { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); background: var(--panel); padding: 8px 14px; border-radius: 10px; pointer-events: none; }

/* Month */
.month { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); padding: 0 12px 12px; }
.month > .dow { text-align: left; padding: 12px 8px 6px; font-weight: 500; }
.cell { min-height: 94px; border-top: 1px solid var(--line); padding: 6px; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.cell.out { background: #fafcfb; }
.cell.out .date { color: #a9b6b1; }
.date { align-self: flex-start; width: 28px; height: 28px; min-height: 0; padding: 0; border-radius: 50%; background: transparent; color: var(--ink); font-weight: 500; font-size: 14px; border: 0; }
.date:hover:not(:disabled) { background: var(--soft); color: var(--accent); }
.cell.today .date { background: var(--ink); color: white; }
.chip { position: static; display: block; flex-direction: row; width: 100%; padding: 3px 7px; border-radius: 6px; font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; box-shadow: none; }
.chip.requested { outline-offset: -2px; }
.more:hover:not(:disabled) { background: var(--soft); }
.more { background: transparent; color: var(--accent); min-height: 0; padding: 2px 4px; font-size: 14px; justify-content: flex-start; border: 0; }

/* Details popover */
.pop { position: fixed; width: min(332px, 94vw); padding: 0; max-height: calc(100dvh - 24px); box-shadow: 0 18px 50px #0f2a1f33; }
.pop::backdrop { background: #142b241a; backdrop-filter: none; }
.pop-content { display: grid; gap: 10px; padding: 18px; overflow-wrap: anywhere; }
.pop-head { display: flex; align-items: center; justify-content: space-between; }
.pop-head h3 { font-size: 19px; }
.field { display: flex; align-items: center; gap: 10px; background: var(--soft); border-radius: 10px; padding: 9px 12px; font-size: 14.5px; }
.field .icon { width: 16px; color: var(--muted); }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.tags { display: flex; flex-wrap: wrap; gap: 6px; }
.pill { font-size: 13.5px; font-weight: 500; padding: 4px 10px; border-radius: 999px; background: var(--soft); }
.pill.confirmed { background: #d1f3e4; color: #005e3e; }
.pill.requested { background: #fde7c7; color: #8a3b00; }
.pill:is(.cancelled, .rejected) { background: #eceff0; color: var(--muted); }
.pill.ai { background: #e4e7fd; color: #3730a3; }
.asked { font-size: 14px; color: var(--muted); font-style: italic; }
.confirm { width: 100%; border-radius: 12px; min-height: 44px; background: var(--ink); }
.confirm:hover:not(:disabled) { background: #000; }

@container workspace (max-width: 1060px) {
  .booking-calendar { grid-template-columns: minmax(0, 1fr); }
  .main { grid-row: 1; }
  .side { grid-template-columns: 242px minmax(0, 1fr); align-content: start; }
  .mini { grid-column: 1; grid-row: 1 / span 2; }
  .side > .mini { border: 0; padding-top: 0; }
  .breakdown { align-self: start; }
}
@container workspace (max-width: 740px) {
  .cal-head { padding: 14px; gap: 10px; }
  .cal-head h2 { font-size: 19px; }
  .nav { order: 1; }
  .views { flex-basis: 100%; order: 2; }
  .views button { flex: 1; }
  .options { padding: 10px 14px 0; gap: 8px 12px; }
  .options .cancelled { margin-left: 0; }
  .scroller { height: 425px; }
  .month { padding: 4px; }
  .cell { min-height: 72px; padding: 3px; }
  .chip { font-size: 13px; padding: 2px 3px; }
  .month > .dow { text-align: center; padding-inline: 0; }
}
@container workspace (max-width: 550px) {
  .side { grid-template-columns: minmax(0, 1fr); }
  .mini { grid-row: auto; }
  .side > .mini { border-top: 1px solid var(--line); padding-top: 14px; }
  .mini-day { border-radius: 12px; }
  .nav { gap: 4px; }
  .today-btn { padding: 4px 9px; }
  .options select { flex: 1; min-width: 112px; }
  .month .cell { gap: 2px; align-items: center; min-height: 67px; }
  .month .chip { height: 6px; width: 80%; font-size: 0; padding: 0; }
  .month .more { font-size: 13px; padding: 0; }
  .date { width: 30px; height: 30px; }
}
</style>
