<script setup lang="ts">
// Staff and admin: facility bookings (FR-42, improvement guide item 9). Residents ask in Telegram (/book); staff
// confirm or reject here and the resident is told with the booking number. An exclusive facility (capacity 1) can be
// confirmed for only one booking per slot; maintenance closures block new bookings. Rules: backend/app/bookings.py.
// FR-48: residents may also ask the AI booking assistant in plain words; fees and deposits, the receipt photo they send,
// "paid", deposit refund or keep (with a reason), and the monthly CSV report.
definePageMeta({ roles: ['staff', 'admin'] })

interface Booking {
  id: number, ref: string, facility: string, unit_no: string, when: string, status: string, note: string | null
  guests: number | null, fee_rm: string, deposit_rm: string, payment: 'free' | 'unpaid' | 'receipt_sent' | 'paid'
  deposit_status: 'none' | 'held' | 'refunded' | 'kept', source: 'command' | 'agent', receipt: boolean
  request_text: string | null, request_text_en: string | null, request_language: 'zh' | 'ta' | null // FR-51
  calendar_status: 'none' | 'added' | 'failed' | 'removed' | 'off', emailed_at: string | null, sync_error: string | null // FR-52
  starts_at: string, ends_at: string
}
interface Facility {
  id: number, code: string, name: string, opens_at: string, closes_at: string
  slot_minutes: number, capacity: number, needs_approval: boolean, active: boolean
  purpose: string | null, fee_rm: string, deposit_rm: string, max_guests: number | null, max_slots: number
}
interface Closure { id: number, facility: string, when: string, reason: string, starts_at: string, ends_at: string }
const STATUS: Record<string, string> = { requested: 'Waiting', confirmed: 'Confirmed', rejected: 'Rejected', cancelled: 'Cancelled' }
const PAYMENT: Record<string, string> = { free: 'Free', unpaid: 'Not paid', receipt_sent: 'Receipt sent – check it', paid: 'Paid' }
const DEPOSIT: Record<string, string> = { none: '', held: 'deposit held', refunded: 'deposit refunded', kept: 'deposit kept' }
const money = (b: { fee_rm: string, deposit_rm: string }) => Number(b.fee_rm) || Number(b.deposit_rm)
  ? `RM${Number(b.fee_rm).toFixed(2)} + RM${Number(b.deposit_rm).toFixed(2)} deposit` : 'Free'
const month = ref(new Date().toISOString().slice(0, 7))
const composio = ref<boolean | null>(null) // FR-52: bookings go to Google Calendar when Composio is set up
const CALENDAR: Record<string, string> = { added: '📅 In Google Calendar', failed: '⚠ Calendar failed', removed: 'Removed from calendar', off: '', none: '' }

const api = useApi()
const bookings = ref<Booking[]>([])
const loaded = ref(false)
const facilities = ref<Facility[]>([])
const closures = ref<Closure[]>([])
const error = ref('')
const message = ref('')
const busy = ref(false)
const notes = reactive<Record<number, string>>({})
const closure = reactive({ facility_id: 0, date: '', from: '08:00', to: '12:00', reason: '' })

async function load() {
  try {
    ;[bookings.value, facilities.value, closures.value] = await Promise.all([
      api<Booking[]>('/bookings'), api<Facility[]>('/bookings/facilities'), api<Closure[]>('/bookings/closures')])
    loaded.value = true
    if (!closure.facility_id) closure.facility_id = facilities.value[0]?.id ?? 0
    composio.value = (await api<{ composio: boolean }>('/bookings/calendar')).composio
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the bookings.')
  }
}
onMounted(load)

async function run(work: () => Promise<unknown>, done: string | ((result: any) => string)) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await work()
    message.value = typeof done === 'string' ? done : done(result)
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please check and try again.')
  } finally {
    busy.value = false
  }
}
const decide = (b: Pick<Booking, 'id' | 'ref'>, approve: boolean) => run(
  () => api(`/bookings/${b.id}/decision`, { method: 'POST', body: { approve, note: notes[b.id] || null } }),
  (r: { sent_to_resident: boolean }) => `${b.ref} ${approve ? 'confirmed' : 'rejected'}. `
    + (r.sent_to_resident ? 'The resident was told on Telegram.' : 'Saved, but the Telegram message could not be sent: please call the resident.'))
const saveFacility = (f: Facility) => run(
  () => api(`/bookings/facilities/${f.id}`, { method: 'POST', body: f }), `${f.name} saved.`)
function addClosure() {
  const at = (t: string) => `${closure.date}T${t}:00+08:00`
  return run(async () => {
    const result = await api<{ clashing_bookings: string[] }>('/bookings/closures', { method: 'POST', body: {
      facility_id: closure.facility_id, starts_at: at(closure.from), ends_at: at(closure.to), reason: closure.reason } })
    if (result.clashing_bookings.length) window.alert(`Already confirmed in that time – please call: ${result.clashing_bookings.join(', ')}`)
  }, 'Closure saved. New bookings in that time are refused.')
}
const pay = (b: Booking, action: 'paid' | 'refund_deposit' | 'keep_deposit') => {
  let note: string | null = null
  if (action === 'keep_deposit') {
    note = window.prompt(`Why is the deposit for ${b.ref} kept? The resident will see this.`)
    if (!note?.trim()) return
  }
  return run(() => api(`/bookings/${b.id}/payment`, { method: 'POST', body: { action, note } }),
    (r: { sent_to_resident: boolean | null }) => `${b.ref}: ${action === 'paid' ? 'marked paid' : action === 'refund_deposit' ? 'deposit refunded' : 'deposit kept'}.`
      + (r.sent_to_resident === false ? ' The Telegram message could not be sent: please call the resident.' : ''))
}
async function openReceipt(b: Booking) {
  try {
    const file = await api<Blob>(`/bookings/${b.id}/receipt`, { responseType: 'blob' })
    window.open(URL.createObjectURL(file), '_blank', 'noopener')
  } catch (e) {
    error.value = errorMessage(e, 'Could not open the receipt.')
  }
}
async function downloadReport() {
  try {
    const file = await api<Blob>('/bookings/report.csv', { query: { month: month.value }, responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = `hunione-bookings-${month.value}.csv`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (e) {
    error.value = errorMessage(e, 'Could not make the report.')
  }
}
const addToCalendar = (b: Booking) => run(() => api(`/bookings/${b.id}/calendar`, { method: 'POST' }),
  (r: { calendar: string | null, emailed: boolean, error: string | null }) => r.error
    ? `${b.ref}: not done – ${r.error}` : `${b.ref}: ${r.calendar === 'added' ? 'in Google Calendar' : 'saved'}${r.emailed ? ', resident emailed' : ''}.`)
const waiting = computed(() => bookings.value.filter(b => b.status === 'requested'))
const coming = computed(() => bookings.value.filter(b => b.status !== 'requested'))
</script>

<template>
  <section class="bookings">
    <div class="page-head">
      <div>
        <h1>Facility bookings</h1>
        <p class="hint">Residents book in Telegram: in plain words with the AI assistant (<code>/book BBQ this Saturday evening for 15</code>), or exactly: <code>/book hall 20/12/2026 18:00</code>. Then <code>/bookings</code>, <code>/cancel BK-000012</code>, and a receipt photo with the caption <code>BK-000012</code>.</p>
      </div>
      <p v-if="composio !== null" class="hint calendar-note">
        <template v-if="composio">📅 Confirmed bookings go to the office's Google Calendar (the resident is invited, so it is in their Google Calendar too) and the resident gets an email.</template>
        <template v-else>Google Calendar is not connected (Composio). Residents with a confirmed email still get the booking by email.</template>
      </p>
      <div class="report">
        <input v-model="month" type="month" aria-label="Report month">
        <button type="button" class="secondary" @click="downloadReport"><FlowIcon name="clipboard" />Monthly report (CSV)</button>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <div class="paper">
      <div class="paper-head"><h2>Waiting for a decision ({{ waiting.length }})</h2></div>
      <p v-if="!waiting.length" class="hint empty">No requests waiting.</p>
      <table v-else>
        <thead><tr><th>Booking</th><th>Facility</th><th>When</th><th>Unit</th><th>Guests · cost</th><th>Reason if rejected</th><th /></tr></thead>
        <tbody>
          <tr v-for="b in waiting" :key="b.id" :id="'booking-' + b.id" tabindex="-1">
            <td data-label="Booking">{{ b.ref }}<span v-if="b.source === 'agent'" class="ai" title="Made with the AI booking assistant">AI</span>
              <p v-if="b.request_text" class="asked" :title="b.request_language ? b.request_text : ''">“{{ b.request_text_en ?? b.request_text }}”<span v-if="b.request_language" class="lang"> · {{ b.request_language === 'zh' ? '中文' : 'தமிழ்' }}</span></p></td><td data-label="Facility">{{ b.facility }}</td>
            <td data-label="When">{{ b.when }}</td><td data-label="Unit">{{ b.unit_no }}</td>
            <td data-label="Guests · cost">{{ b.guests ? `${b.guests} people · ` : '' }}{{ money(b) }}</td>
            <td data-label="Reason"><input v-model="notes[b.id]" maxlength="300" placeholder="Only for a rejection" aria-label="Reason"></td>
            <td class="actions">
              <button type="button" :disabled="busy" @click="decide(b, true)">Confirm</button>
              <button type="button" class="secondary" :disabled="busy || !notes[b.id]?.trim()" @click="decide(b, false)">Reject</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <BookingCalendar v-if="loaded" :bookings="bookings" :closures="closures" :facilities="facilities" :busy="busy"
                     @confirm="decide($event, true)" />

    <div class="paper">
      <div class="paper-head"><h2>Coming bookings</h2></div>
      <p v-if="!coming.length" class="hint empty">Nothing booked yet.</p>
      <table v-else>
        <thead><tr><th>Booking</th><th>Facility</th><th>When</th><th>Unit</th><th>Status</th><th>Payment</th><th>Calendar · email</th><th /></tr></thead>
        <tbody>
          <tr v-for="b in coming" :key="b.id" :id="'booking-' + b.id" tabindex="-1">
            <td data-label="Booking">{{ b.ref }}<span v-if="b.source === 'agent'" class="ai" title="Made with the AI booking assistant">AI</span>
              <p v-if="b.request_text" class="asked" :title="b.request_language ? b.request_text : ''">“{{ b.request_text_en ?? b.request_text }}”<span v-if="b.request_language" class="lang"> · {{ b.request_language === 'zh' ? '中文' : 'தமிழ்' }}</span></p></td><td data-label="Facility">{{ b.facility }}</td>
            <td data-label="When">{{ b.when }}</td><td data-label="Unit">{{ b.unit_no }}<template v-if="b.guests"><br><span class="hint">{{ b.guests }} people</span></template></td>
            <td data-label="Status">{{ STATUS[b.status] }}<template v-if="b.note"> – {{ b.note }}</template></td>
            <td data-label="Payment"><span :class="{ late: b.payment === 'receipt_sent' }">{{ PAYMENT[b.payment] }}</span><template v-if="b.payment !== 'free'"><br><span class="hint">{{ money(b) }}<template v-if="DEPOSIT[b.deposit_status]"> · {{ DEPOSIT[b.deposit_status] }}</template></span></template></td>
            <td data-label="Calendar · email">
              <span :class="{ late: b.calendar_status === 'failed' }" :title="b.sync_error ?? ''">{{ CALENDAR[b.calendar_status] }}</span>
              <template v-if="b.emailed_at"><br><span class="hint">✉ Emailed</span></template>
              <button v-if="b.status === 'confirmed' && ['none', 'failed', 'off'].includes(b.calendar_status) && (composio || !b.emailed_at)" type="button" class="link" :disabled="busy" @click="addToCalendar(b)">{{ b.calendar_status === 'failed' ? 'Try again' : composio ? 'Add to calendar' : 'Send email' }}</button>
            </td>
            <td class="actions">
              <button v-if="b.receipt" type="button" class="secondary" @click="openReceipt(b)">Receipt</button>
              <button v-if="['unpaid', 'receipt_sent'].includes(b.payment)" type="button" class="secondary" :disabled="busy" @click="pay(b, 'paid')">Mark paid</button>
              <template v-if="b.deposit_status === 'held'">
                <button type="button" class="secondary" :disabled="busy" @click="pay(b, 'refund_deposit')">Refund deposit</button>
                <button type="button" class="secondary" :disabled="busy" @click="pay(b, 'keep_deposit')">Keep deposit</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="grid">
      <div class="paper">
        <div class="paper-head"><h2>Facilities</h2></div>
        <table>
          <thead><tr><th>Facility</th><th>Hours</th><th>Slot (min)</th><th>Capacity</th><th>Fee / slot (RM)</th><th>Deposit (RM)</th><th>Most guests</th><th>Most slots</th><th>Approval</th><th>On</th><th /></tr></thead>
          <tbody>
            <tr v-for="f in facilities" :key="f.id">
              <td data-label="Facility"><strong>{{ f.name }}</strong><br><code>{{ f.code }}</code><template v-if="f.purpose"> <span class="hint">· {{ f.purpose }}</span></template></td>
              <td data-label="Hours"><input v-model="f.opens_at" type="time" aria-label="Opens"> – <input v-model="f.closes_at" type="time" aria-label="Closes"></td>
              <td data-label="Slot"><input v-model.number="f.slot_minutes" type="number" min="30" max="480" step="30" aria-label="Slot minutes"></td>
              <td data-label="Capacity"><input v-model.number="f.capacity" type="number" min="1" max="200" aria-label="Capacity" :title="f.capacity === 1 ? 'Exclusive' : 'Shared'"></td>
              <td data-label="Fee"><input v-model="f.fee_rm" type="number" min="0" max="10000" step="1" aria-label="Fee per slot"></td>
              <td data-label="Deposit"><input v-model="f.deposit_rm" type="number" min="0" max="10000" step="1" aria-label="Deposit"></td>
              <td data-label="Most guests"><input v-model.number="f.max_guests" type="number" min="1" max="1000" aria-label="Most guests"></td>
              <td data-label="Most slots"><input v-model.number="f.max_slots" type="number" min="1" max="12" aria-label="Most slots in a row"></td>
              <td data-label="Approval"><input v-model="f.needs_approval" type="checkbox" aria-label="Needs approval"></td>
              <td data-label="On"><input v-model="f.active" type="checkbox" aria-label="Bookable"></td>
              <td><button type="button" class="secondary" :disabled="busy" @click="saveFacility(f)">Save</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <form class="card form" @submit.prevent="addClosure">
        <h2>Close for maintenance</h2>
        <label>Facility <select v-model="closure.facility_id"><option v-for="f in facilities" :key="f.id" :value="f.id">{{ f.name }}</option></select></label>
        <label>Date <input v-model="closure.date" type="date" required></label>
        <div class="times"><label>From <input v-model="closure.from" type="time" required></label><label>To <input v-model="closure.to" type="time" required></label></div>
        <label>Reason <input v-model="closure.reason" minlength="3" maxlength="120" required placeholder="e.g. Pool cleaning"></label>
        <button type="submit" :disabled="busy">Save closure</button>
        <ul v-if="closures.length" class="hint">
          <li v-for="c in closures" :key="c.id">{{ c.facility }}: {{ c.when }} – {{ c.reason }}</li>
        </ul>
      </form>
    </div>
  </section>
</template>

<style scoped>
.bookings { display: grid; gap: var(--gap); }
.grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--gap); align-items: start; }
.grid .form { max-width: 520px; }
tr[tabindex]:focus { background: var(--tint); outline: 2px solid var(--accent); outline-offset: -2px; }
.report { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.ai { margin-left: 6px; font-size: 13.5px; font-weight: 700; padding: 1px 6px; border-radius: 999px; background: var(--tint); color: var(--accent); }
.late { color: var(--red); font-weight: 500; }
.asked { margin: 4px 0 0; max-width: 260px; color: var(--muted); font-size: 14px; }
.lang { color: var(--violet); font-weight: 500; }
.calendar-note { margin-top: 4px; }
button.link { background: none; border: 0; padding: 0; color: var(--accent); text-decoration: underline; cursor: pointer; font-size: 14px; }
.actions { display: flex; gap: 6px; justify-content: end; }
.form { display: grid; gap: 10px; }
.form label { display: grid; gap: 4px; }
.times { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
td input[type=number] { width: 80px; }
td input[type=time] { width: 110px; }
</style>
