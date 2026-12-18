<script setup lang="ts">
// FR-56: branch office holidays. A JMB admin sets their own office's holidays; HQ sets any property's (on the HQ
// Dashboard's Holiday calendar it sees every property). No HQ approval: HQ gets a notification, residents get a
// Telegram notice. While the office is closed, complaints, emergencies, bookings and ticket tracking keep working,
// and the bot tells residents when the office reopens. Rules: backend/app/routers/holidays.py.
definePageMeta({ roles: ['staff', 'admin'] })

interface Holiday {
  id: number, property_id: number, property: string, title: string, starts_on: string, ends_on: string
  reopens_on: string, emergency_phone: string | null, notify_residents: boolean, created_at: string
  cancelled_at: string | null, by: string | null, state: 'upcoming' | 'closed' | 'finished' | 'cancelled'
}
interface Data { items: Holiday[], properties: { id: number, name: string }[], today: string, can_edit: boolean }

const api = useApi()
const { state } = useProperty()
const data = ref<Data | null>(null)
const error = ref('')
const message = ref('')
const busy = ref(false)
const showPast = ref(false)
const form = reactive({ property_id: 0, title: '', starts_on: '', ends_on: '', reopens_on: '', emergency_phone: '', notify_residents: true })
const allProperties = computed(() => !state.value.current)  // HQ on its all-properties overview

const STATES = { closed: 'Closed now', upcoming: 'Upcoming', finished: 'Finished', cancelled: 'Cancelled' }
const fmt = (iso: string) => new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso + 'T00:00:00'))
const nextDay = (iso: string) => {
  const d = new Date(iso + 'T00:00:00Z')
  d.setUTCDate(d.getUTCDate() + 1)
  return d.toISOString().slice(0, 10)
}
const shown = computed(() => (data.value?.items ?? []).filter(h => showPast.value || ['closed', 'upcoming'].includes(h.state)))
const closedNow = computed(() => (data.value?.items ?? []).filter(h => h.state === 'closed'))

async function load() {
  try {
    data.value = await api<Data>('/holidays')
    if (!form.property_id) form.property_id = data.value.properties[0]?.id ?? 0
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the holidays.')
  }
}
onMounted(load)
watch(() => form.ends_on, (end, before) => {
  // Reopening defaults to the day after the holiday, until the person changes it.
  if (end && (!form.reopens_on || (before && form.reopens_on === nextDay(before)))) form.reopens_on = nextDay(end)
})
watch(() => form.starts_on, start => { if (start && (!form.ends_on || form.ends_on < start)) form.ends_on = start })

async function save() {
  const name = allProperties.value ? data.value?.properties.find(p => p.id === form.property_id)?.name : state.value.current?.name
  const told = form.notify_residents ? ' Residents get a Telegram notice and HQ is notified.' : ' HQ is notified; residents are not messaged.'
  if (!window.confirm(`Close the ${name} management office for "${form.title}" (${fmt(form.starts_on)} – ${fmt(form.ends_on)})?${told}`)) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api<{ property: string, reopens_on: string }>('/holidays', {
      method: 'POST',
      body: { ...form, property_id: allProperties.value ? form.property_id : null, reopens_on: form.reopens_on || null, emergency_phone: form.emergency_phone || null },
    })
    message.value = `${result.property}: office closure saved. Reopens ${fmt(result.reopens_on)}.`
    Object.assign(form, { title: '', starts_on: '', ends_on: '', reopens_on: '', emergency_phone: '' })
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not save the holiday.')
  } finally {
    busy.value = false
  }
}

async function cancel(h: Holiday) {
  if (!window.confirm(`Cancel "${h.title}" at ${h.property}? The office keeps its normal hours${h.notify_residents ? ' and residents are told' : ''}.`)) return
  try {
    await api(`/holidays/${h.id}/cancel`, { method: 'POST' })
    message.value = `${h.title} cancelled.`
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not cancel the holiday.')
  }
}
</script>

<template>
  <section class="holidays">
    <div class="page-head">
      <div>
        <p class="eyebrow">{{ allProperties ? 'HQ Management · All properties' : state.current?.name }}</p>
        <h1>{{ allProperties ? 'Holiday calendar' : 'Office holidays' }}</h1>
        <p class="hint">When the management office is closed, residents can still report problems on Telegram:
          emergencies are handled at once, normal complaints wait for the office, bookings keep working.
          Ticket deadlines do not change.</p>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <div v-if="closedNow.length" class="closed-now">
      <article v-for="h in closedNow" :key="h.id" class="card closed-card">
        <span class="dot" />
        <div>
          <strong>{{ h.property }} office closed – {{ h.title }}</strong>
          <p class="hint">Until {{ fmt(h.ends_on) }} · reopens {{ fmt(h.reopens_on) }} · emergency {{ h.emergency_phone }}</p>
        </div>
      </article>
    </div>

    <div class="layout">
      <form v-if="data?.can_edit" class="card form" @submit.prevent="save">
        <h2>Create holiday notice</h2>
        <label v-if="allProperties">Property
          <select v-model.number="form.property_id" required>
            <option v-for="p in data.properties" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </label>
        <label>Holiday title <input v-model="form.title" required minlength="3" maxlength="80" placeholder="e.g. Christmas Holiday"></label>
        <div class="dates">
          <label>Start date <input v-model="form.starts_on" type="date" required :min="data.today"></label>
          <label>End date <input v-model="form.ends_on" type="date" required :min="form.starts_on || data.today"></label>
        </div>
        <label>Reopening date <input v-model="form.reopens_on" type="date" :min="form.ends_on ? nextDay(form.ends_on) : data.today">
          <span class="hint">Normally the day after the holiday.</span></label>
        <label>Emergency contact <input v-model="form.emergency_phone" maxlength="30" placeholder="Empty: the property's guardhouse number"></label>
        <label class="check"><input v-model="form.notify_residents" type="checkbox"> Notify residents on Telegram</label>
        <p class="hint">HQ is always notified. No HQ approval is needed.</p>
        <button type="submit" :disabled="busy">Save holiday notice</button>
      </form>

      <div class="paper">
        <div class="paper-head">
          <h2>{{ showPast ? 'All holidays' : 'Current and upcoming' }} ({{ shown.length }})</h2>
          <label class="check"><input v-model="showPast" type="checkbox"> Show past and cancelled</label>
        </div>
        <p v-if="!shown.length" class="hint empty">No office holidays planned.</p>
        <table v-else>
          <thead><tr><th v-if="allProperties">Property</th><th>Holiday</th><th>Office closed</th><th>Reopens</th><th>Status</th><th /></tr></thead>
          <tbody>
            <tr v-for="h in shown" :key="h.id">
              <td v-if="allProperties" data-label="Property"><strong>{{ h.property }}</strong></td>
              <td data-label="Holiday"><span><strong>{{ h.title }}</strong><br><span class="hint">by {{ h.by ?? '–' }}{{ h.notify_residents ? ' · residents told' : '' }}</span></span></td>
              <td data-label="Office closed">{{ h.starts_on === h.ends_on ? fmt(h.starts_on) : fmt(h.starts_on) + ' – ' + fmt(h.ends_on) }}</td>
              <td data-label="Reopens">{{ fmt(h.reopens_on) }}</td>
              <td data-label="Status"><span class="chip" :class="'s-' + h.state">{{ STATES[h.state] }}</span></td>
              <td><button v-if="data?.can_edit && ['closed', 'upcoming'].includes(h.state)" type="button" class="secondary" @click="cancel(h)">Cancel</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<style scoped>
.holidays { display: grid; gap: var(--gap); }
.page-head .hint { max-width: 760px; margin-top: 6px; }
.layout { display: grid; grid-template-columns: minmax(280px, 380px) minmax(0, 1fr); gap: var(--gap); align-items: start; }
.form { display: grid; gap: 12px; }
.form label { display: grid; gap: 4px; }
.form .check, .paper-head .check { display: flex; align-items: center; gap: 8px; font-weight: 500; }
.dates { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.closed-now { display: grid; gap: 10px; }
.closed-card { display: flex; gap: 14px; align-items: center; padding: 14px 18px; border-left: 4px solid #2f6fd6; }
.dot { width: 12px; height: 12px; border-radius: 50%; background: #2f6fd6; flex: none; }
.s-closed { background: #e3ecfb; color: #1f4fa3; }
.s-upcoming { background: var(--tint); color: #7a4b00; }
.s-finished, .s-cancelled { background: var(--soft); color: var(--muted); }
.paper-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
@container workspace (max-width: 900px) { .layout { grid-template-columns: minmax(0, 1fr); } }
</style>
