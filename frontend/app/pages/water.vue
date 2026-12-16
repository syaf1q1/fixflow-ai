<script setup lang="ts">
// Staff and admin: water bills from meter readings (FR-43, improvement guide item 6). Code calculates the use and the
// charge; unusual readings are flagged; every bill is a draft until staff verify and issue it. Rules:
// backend/app/routers/water.py.
definePageMeta({ roles: ['staff', 'admin'] })

interface Reading {
  id: number, unit: string, period: string, previous_m3: string, current_m3: string, consumption_m3: string
  amount_rm: string, flag: string | null, status: 'draft' | 'issued', changes: number
}
interface WaterSettings { water_managed: boolean, tier1_m3: string, tier1_rate: string, tier2_rate: string, minimum_rm: string }

const api = useApi()
const { user } = useAuth()
const period = ref(new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 7))
const readings = ref<Reading[]>([])
const rules = ref<WaterSettings | null>(null)
const form = reactive({ unit: '', current_m3: '', previous_m3: '' })
const fix = reactive<{ id: number | null, current_m3: string, reason: string }>({ id: null, current_m3: '', reason: '' })
const notes = reactive<Record<number, string>>({})
const error = ref('')
const message = ref('')
const busy = ref(false)

async function load() {
  try {
    rules.value = await api<WaterSettings>('/water/settings')
    readings.value = await api<Reading[]>('/water/readings', { query: { period: period.value } })
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the water bills.')
  }
}
watch(period, load)
onMounted(load)

async function run(work: () => Promise<unknown>, done: (r: any) => string) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    message.value = done(await work())
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please check and try again.')
  } finally {
    busy.value = false
  }
}
const addReading = () => run(() => api<Reading>('/water/readings', { method: 'POST', body: {
  unit: form.unit, period: period.value, current_m3: form.current_m3, previous_m3: form.previous_m3 || null } }),
(r: Reading) => {
  Object.assign(form, { unit: '', current_m3: '', previous_m3: '' })
  return `${r.unit}: ${r.consumption_m3} m³ = RM ${r.amount_rm} (draft${r.flag ? ', flagged for review' : ''}).`
})
const issue = (r: Reading) => run(() => api(`/water/readings/${r.id}/issue`, { method: 'POST', body: { checked_note: notes[r.id] || null } }),
  () => `${r.unit}: water bill issued.`)
const correct = () => run(() => api<Reading>(`/water/readings/${fix.id}/correct`, { method: 'POST', body: { current_m3: fix.current_m3, reason: fix.reason } }),
  (r: Reading) => {
    fix.id = null
    return `${r.unit} corrected: ${r.consumption_m3} m³ = RM ${r.amount_rm}. The old reading is kept in the history.`
  })
const setManaged = (managed: boolean) => run(() => api('/water/settings', { method: 'POST', body: { water_managed: managed } }),
  () => managed ? 'The JMB now makes water bills here.' : 'Residents pay the water company directly: no JMB water bills.')
const total = computed(() => readings.value.reduce((sum, r) => sum + Number(r.amount_rm), 0))
</script>

<template>
  <section class="water">
    <div class="page-head">
      <div>
        <h1>Water bills</h1>
        <p class="hint">From meter readings. FixFlow calculates the use and the charge; staff check each draft before it is issued.</p>
      </div>
      <label class="field">Month <input v-model="period" type="month" aria-label="Month"></label>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <div v-if="rules" class="card rules">
      <template v-if="rules.water_managed">
        <span>Rates: first {{ rules.tier1_m3 }} m³ at RM {{ rules.tier1_rate }}/m³, then RM {{ rules.tier2_rate }}/m³, at least RM {{ rules.minimum_rm }} a bill.</span>
        <button v-if="user?.role === 'admin'" type="button" class="secondary" :disabled="busy" @click="setManaged(false)">Residents pay the water company directly</button>
      </template>
      <template v-else>
        <strong>Residents here pay the water company directly – the JMB makes no water bills.</strong>
        <button v-if="user?.role === 'admin'" type="button" class="secondary" :disabled="busy" @click="setManaged(true)">The JMB bills water here</button>
      </template>
    </div>

    <form v-if="rules?.water_managed" class="card filters" @submit.prevent="addReading">
      <label class="field">Unit <input v-model="form.unit" required maxlength="10" placeholder="A-12-03"></label>
      <label class="field">Current reading (m³) <input v-model="form.current_m3" required inputmode="decimal" pattern="\d+(\.\d)?"></label>
      <label class="field">Previous reading (first time only) <input v-model="form.previous_m3" inputmode="decimal" pattern="\d+(\.\d)?"></label>
      <button type="submit" :disabled="busy">Calculate draft</button>
    </form>

    <div class="paper">
      <div class="paper-head"><h2>{{ period }} · {{ readings.length }} reading{{ readings.length === 1 ? '' : 's' }} · RM {{ total.toFixed(2) }}</h2></div>
      <p v-if="!readings.length" class="hint empty">No readings for this month yet.</p>
      <table v-else>
        <thead><tr><th>Unit</th><th>Previous → current</th><th>Used</th><th>Charge</th><th>Check</th><th>Status</th><th /></tr></thead>
        <tbody>
          <tr v-for="r in readings" :key="r.id" :class="{ flagged: r.flag && r.status === 'draft' }">
            <td data-label="Unit">{{ r.unit }}</td>
            <td data-label="Reading">{{ r.previous_m3 }} → {{ r.current_m3 }}<span v-if="r.changes" class="hint"> · corrected {{ r.changes }}×</span></td>
            <td data-label="Used">{{ r.consumption_m3 }} m³</td>
            <td data-label="Charge">RM {{ r.amount_rm }}</td>
            <td data-label="Check">{{ r.flag ?? 'Looks normal' }}</td>
            <td data-label="Status">{{ r.status === 'issued' ? 'Issued' : 'Draft' }}</td>
            <td class="actions">
              <template v-if="r.status === 'draft'">
                <input v-if="r.flag" v-model="notes[r.id]" maxlength="200" placeholder="How was it checked?" aria-label="Checked note">
                <button type="button" :disabled="busy" @click="issue(r)">Verify and issue</button>
                <button type="button" class="secondary" @click="Object.assign(fix, { id: r.id, current_m3: r.current_m3, reason: '' })">Correct</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
      <form v-if="fix.id" class="filters correct" @submit.prevent="correct">
        <label class="field">Corrected current reading (m³) <input v-model="fix.current_m3" required inputmode="decimal"></label>
        <label class="field">Reason <input v-model="fix.reason" required minlength="3" maxlength="200" placeholder="e.g. Misread the meter"></label>
        <button type="submit" :disabled="busy">Save correction</button>
        <button type="button" class="secondary" @click="fix.id = null">Cancel</button>
      </form>
    </div>
  </section>
</template>

<style scoped>
.water { display: grid; gap: var(--gap); }
.rules { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }
.filters { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; }
.field { display: grid; gap: 4px; font-size: 13px; }
.actions { display: flex; gap: 6px; flex-wrap: wrap; justify-content: end; }
tr.flagged td:first-child { box-shadow: inset 3px 0 0 #d97706; }
.correct { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line); }
</style>
