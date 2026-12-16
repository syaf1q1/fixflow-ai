<script setup lang="ts">
// Staff and admin: facility bookings (FR-42, improvement guide item 9). Residents ask in Telegram (/book); staff
// confirm or reject here and the resident is told with the booking number. An exclusive facility (capacity 1) can be
// confirmed for only one booking per slot; maintenance closures block new bookings. Rules: backend/app/bookings.py.
definePageMeta({ roles: ['staff', 'admin'] })

interface Booking { id: number, ref: string, facility: string, unit_no: string, when: string, status: string, note: string | null }
interface Facility {
  id: number, code: string, name: string, opens_at: string, closes_at: string
  slot_minutes: number, capacity: number, needs_approval: boolean, active: boolean
}
interface Closure { id: number, facility: string, when: string, reason: string }
const STATUS: Record<string, string> = { requested: 'Waiting', confirmed: 'Confirmed', rejected: 'Rejected', cancelled: 'Cancelled' }

const api = useApi()
const bookings = ref<Booking[]>([])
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
    if (!closure.facility_id) closure.facility_id = facilities.value[0]?.id ?? 0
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
const decide = (b: Booking, approve: boolean) => run(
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
const waiting = computed(() => bookings.value.filter(b => b.status === 'requested'))
const coming = computed(() => bookings.value.filter(b => b.status !== 'requested'))
</script>

<template>
  <section class="bookings">
    <div class="page-head">
      <div>
        <h1>Facility bookings</h1>
        <p class="hint">Residents book in Telegram: <code>/book</code> for the list, <code>/book hall 20/12/2026 18:00</code> to ask, <code>/bookings</code>, <code>/cancel BK-000012</code>.</p>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <div class="paper">
      <div class="paper-head"><h2>Waiting for a decision ({{ waiting.length }})</h2></div>
      <p v-if="!waiting.length" class="hint empty">No requests waiting.</p>
      <table v-else>
        <thead><tr><th>Booking</th><th>Facility</th><th>When</th><th>Unit</th><th>Reason if rejected</th><th /></tr></thead>
        <tbody>
          <tr v-for="b in waiting" :key="b.id">
            <td data-label="Booking">{{ b.ref }}</td><td data-label="Facility">{{ b.facility }}</td>
            <td data-label="When">{{ b.when }}</td><td data-label="Unit">{{ b.unit_no }}</td>
            <td data-label="Reason"><input v-model="notes[b.id]" maxlength="300" placeholder="Only for a rejection" aria-label="Reason"></td>
            <td class="actions">
              <button type="button" :disabled="busy" @click="decide(b, true)">Confirm</button>
              <button type="button" class="secondary" :disabled="busy || !notes[b.id]?.trim()" @click="decide(b, false)">Reject</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="paper">
      <div class="paper-head"><h2>Coming bookings</h2></div>
      <p v-if="!coming.length" class="hint empty">Nothing booked yet.</p>
      <table v-else>
        <thead><tr><th>Booking</th><th>Facility</th><th>When</th><th>Unit</th><th>Status</th></tr></thead>
        <tbody>
          <tr v-for="b in coming" :key="b.id">
            <td data-label="Booking">{{ b.ref }}</td><td data-label="Facility">{{ b.facility }}</td>
            <td data-label="When">{{ b.when }}</td><td data-label="Unit">{{ b.unit_no }}</td>
            <td data-label="Status">{{ STATUS[b.status] }}<template v-if="b.note"> – {{ b.note }}</template></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="grid">
      <div class="paper">
        <div class="paper-head"><h2>Facilities</h2></div>
        <table>
          <thead><tr><th>Facility</th><th>Hours</th><th>Slot (min)</th><th>Capacity</th><th>Approval</th><th>On</th><th /></tr></thead>
          <tbody>
            <tr v-for="f in facilities" :key="f.id">
              <td data-label="Facility"><strong>{{ f.name }}</strong><br><code>{{ f.code }}</code></td>
              <td data-label="Hours"><input v-model="f.opens_at" type="time" aria-label="Opens"> – <input v-model="f.closes_at" type="time" aria-label="Closes"></td>
              <td data-label="Slot"><input v-model.number="f.slot_minutes" type="number" min="30" max="480" step="30" aria-label="Slot minutes"></td>
              <td data-label="Capacity"><input v-model.number="f.capacity" type="number" min="1" max="200" aria-label="Capacity" :title="f.capacity === 1 ? 'Exclusive' : 'Shared'"></td>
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
.grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr); gap: var(--gap); align-items: start; }
.actions { display: flex; gap: 6px; justify-content: end; }
.form { display: grid; gap: 10px; }
.form label { display: grid; gap: 4px; }
.times { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
td input[type=number] { width: 80px; }
td input[type=time] { width: 110px; }
@media (max-width: 1100px) { .grid { grid-template-columns: minmax(0, 1fr); } }
</style>
