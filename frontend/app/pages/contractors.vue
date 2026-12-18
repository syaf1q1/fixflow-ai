<script setup lang="ts">
// The management company contracts the JMB panel companies (FR-45): contract dates, which properties each company is
// contracted for, and how it performs. A company only gets jobs in properties it is contracted for, while its contract
// runs (checked on the server when staff assign a contractor). Contractor logins are added on the Accounts page.
definePageMeta({ roles: ['manager'] })

interface Company {
  id: number, name: string, trade: string, active: boolean, contract_start: string | null, contract_end: string | null
  contract_note: string | null, logins: number, property_ids: number[], jobs: number, finished: number, open: number
  went_overdue: number, contract: 'running' | 'ends soon' | 'expired' | 'not started' | 'inactive'
}
interface PropertyOption { id: number, name: string, kind: string }
const TRADES = ['plumbing', 'electrical', 'lift', 'cleaning', 'security', 'general', 'landscaping', 'pest_control', 'civil', 'gate']
const STATE: Record<string, string> = { 'running': 'chip fee-paid', 'ends soon': 'chip fee-partial', 'expired': 'chip fee-unpaid', 'not started': 'chip', 'inactive': 'chip' }

const api = useApi()
const companies = ref<Company[]>([])
const properties = ref<PropertyOption[]>([])
const error = ref('')
const message = ref('')
const busy = ref(false)
const editing = ref<number | 'new' | null>(null)
const blank = () => ({ name: '', trade: 'general', active: true, contract_start: '', contract_end: '', contract_note: '', property_ids: [] as number[] })
const form = reactive(blank())

async function load() {
  try {
    const data = await api<{ companies: Company[], properties: PropertyOption[] }>('/contractors')
    companies.value = data.companies
    properties.value = data.properties
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the contractors.')
  }
}
onMounted(load)

function edit(c: Company | null) {
  if (c && editing.value === c.id) {
    editing.value = null
    return
  }
  editing.value = c ? c.id : 'new'
  Object.assign(form, c
    ? { name: c.name, trade: c.trade, active: c.active, contract_start: c.contract_start ?? '', contract_end: c.contract_end ?? '', contract_note: c.contract_note ?? '', property_ids: [...c.property_ids] }
    : blank())
}
async function removeCompany(c: Company) {
  if (!window.confirm(`Remove ${c.name} from the panel? With past jobs, its contract ends today and its logins are deactivated `
    + '(the jobs keep its name); with none, it is deleted with its logins.')) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const r = await api<{ deleted: boolean, logins_stopped: number }>(`/contractors/${c.id}/remove`, { method: 'POST' })
    message.value = r.deleted ? `${c.name} deleted.` : `${c.name}: contract ended today, ${r.logins_stopped} login(s) deactivated.`
    editing.value = null
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not remove the company.')
  } finally {
    busy.value = false
  }
}
async function save() {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const body = { ...form, contract_start: form.contract_start || null, contract_end: form.contract_end || null, contract_note: form.contract_note || null }
    const path = editing.value === 'new' ? '/contractors' : `/contractors/${editing.value}`
    const saved = await api<Company>(path, { method: 'POST', body })
    message.value = `${saved.name} saved – contract ${saved.contract}, ${saved.property_ids.length} propert${saved.property_ids.length === 1 ? 'y' : 'ies'}.`
    editing.value = null
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not save. Check the dates and the properties.')
  } finally {
    busy.value = false
  }
}
const names = (ids: number[]) => properties.value.filter(p => ids.includes(p.id)).map(p => p.name).join(', ') || 'No property'
const day = (v: string | null) => v ? new Date(`${v}T00:00:00+08:00`).toLocaleDateString('en-MY', { day: 'numeric', month: 'short', year: 'numeric' }) : '–'
</script>

<template>
  <section class="contractors">
    <div class="page-head">
      <div>
        <h1>Contractors and contracts</h1>
        <p class="hint">The panel companies the management company has contracted, the properties each one serves, and their last 90 days.</p>
      </div>
      <button type="button" @click="edit(null)"><FlowIcon name="plus" />Contract a company</button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <form v-if="editing !== null" class="card form" @submit.prevent="save">
      <h2>{{ editing === 'new' ? 'New contract' : `Contract – ${form.name}` }}</h2>
      <div class="fields">
        <label>Company name <input v-model="form.name" required minlength="3" maxlength="150"></label>
        <label>Trade <select v-model="form.trade"><option v-for="t in TRADES" :key="t" :value="t">{{ t }}</option></select></label>
        <label>Contract starts <input v-model="form.contract_start" type="date"></label>
        <label>Contract ends <input v-model="form.contract_end" type="date" :min="form.contract_start || undefined"></label>
        <label class="wide">Note (e.g. rates, call-out time) <input v-model="form.contract_note" maxlength="200"></label>
        <label class="check"><input v-model="form.active" type="checkbox"> Active</label>
      </div>
      <fieldset>
        <legend>Contracted for</legend>
        <label v-for="p in properties" :key="p.id" class="check"><input v-model="form.property_ids" type="checkbox" :value="p.id"> {{ p.name }}</label>
      </fieldset>
      <div class="buttons"><button type="submit" :disabled="busy">Save contract</button><button type="button" class="secondary" @click="editing = null">Cancel</button></div>
    </form>

    <div class="paper">
      <table>
        <thead><tr><th>Company</th><th>Contract</th><th>Properties</th><th>Jobs (90 d)</th><th>Finished</th><th>Open now</th><th>Went overdue</th><th /></tr></thead>
        <tbody>
          <tr v-for="c in companies" :key="c.id">
            <td data-label="Company"><strong>{{ c.name }}</strong><br><span class="hint">{{ c.trade }} · {{ c.logins }} login{{ c.logins === 1 ? '' : 's' }}</span></td>
            <td data-label="Contract"><span :class="STATE[c.contract]">{{ c.contract }}</span><br><span class="hint">{{ day(c.contract_start) }} – {{ day(c.contract_end) }}</span></td>
            <td data-label="Properties">{{ names(c.property_ids) }}</td>
            <td data-label="Jobs">{{ c.jobs }}</td>
            <td data-label="Finished">{{ c.finished }}</td>
            <td data-label="Open">{{ c.open }}</td>
            <td data-label="Overdue" :class="{ late: c.went_overdue }">{{ c.went_overdue }}</td>
            <td class="row-actions"><button type="button" class="secondary" @click="edit(c)">{{ editing === c.id ? 'Close' : 'Edit' }}</button>
              <button type="button" class="secondary danger-text" :disabled="busy" @click="removeCompany(c)">Remove</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.contractors { display: grid; gap: var(--gap); }
.form { display: grid; gap: 12px; }
.fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px 14px; }
.fields label { display: grid; gap: 4px; }
.wide { grid-column: span 2; }
fieldset { border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; display: flex; flex-wrap: wrap; gap: 8px 18px; }
.check { display: flex !important; align-items: center; gap: 8px; }
.late { color: var(--red); font-weight: 700; }
.fee-paid { background: #dcfce7; color: #166534; }
.fee-partial { background: #fef3c7; color: #92400e; }
.fee-unpaid { background: #fee2e2; color: #991b1b; }
.row-actions { display: flex; gap: 6px; justify-content: end; }
.danger-text { color: var(--red); }
</style>
