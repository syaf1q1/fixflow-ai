<script setup lang="ts">
// Staff and admin: monthly maintenance fees (FR-40) and reminders (FR-41), improvement guide items 5 and 7.
// Staff issue the month's invoices, record the payments they receive and see billed / collected / outstanding.
// Reminders go to each unit's billing email on the 25th and, if still unpaid, the day after the cutoff at 8 AM.
definePageMeta({ roles: ['staff', 'admin'] })

interface Totals {
  units_billed: number, billed_rm: string, collected_rm: string, outstanding_rm: string
  collection_rate: number | null, paid: number, partial: number, unpaid: number
}
interface Summary extends Totals {
  period: string
  settings: { monthly_fee_rm: string, reminder_day: number, cutoff_day: number, followup_hour: number }
  by_block: (Totals & { block: string })[]
}
interface Invoice {
  id: number, unit: string, block: string, billing_email: string | null
  amount_rm: string, paid_rm: string, balance_rm: string, status: 'paid' | 'partial' | 'unpaid'
}
const STATUS: Record<string, string> = { paid: 'Paid', partial: 'Partly paid', unpaid: 'Unpaid' }

const { areaLabel, areaCodes } = usePropertyAreas()
const api = useApi()
const { user } = useAuth()
const now = new Date(Date.now() + 8 * 3600_000)
const period = ref(now.toISOString().slice(0, 7))
const filters = reactive({ status: '', block: '', q: '' })
const pager = reactive({ page: 1, size: 25, total: 0 })
const summary = ref<Summary | null>(null)
const invoices = ref<Invoice[]>([])
const error = ref('')
const message = ref('')
const busy = ref(false)
const paying = ref<number | null>(null)
const payment = reactive({ amount_rm: '', paid_on: now.toISOString().slice(0, 10), method: 'transfer', reference: '' })
const emailFor = ref<string | null>(null)
const billingEmail = ref('')
const rules = reactive({ monthly_fee_rm: '250.00', reminder_day: 25, cutoff_day: 28, followup_hour: 8 })

async function load() {
  try {
    const query: Record<string, string | number> = { period: period.value, page: pager.page, page_size: pager.size }
    for (const [key, value] of Object.entries(filters)) if (value) query[key] = value
    const [totals, list] = await Promise.all([
      api<Summary>('/fees/summary', { query: { period: period.value } }),
      api<Paged<Invoice>>('/fees/invoices', { query })])
    summary.value = totals
    Object.assign(rules, totals.settings)
    invoices.value = list.items
    pager.total = list.total
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the fees.')
  }
}
watch(() => [period.value, filters.status, filters.block].join(), () => {
  if (pager.page === 1) load()
  else pager.page = 1
})
watch(() => [pager.page, pager.size].join(), load)
onMounted(load)

async function run<T>(work: () => Promise<T>, done: (result: T) => string) {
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
const issue = () => run(() => api<{ invoices_made: number }>('/fees/issue', { method: 'POST', body: { period: period.value } }),
  r => r.invoices_made ? `${r.invoices_made} invoices issued for ${period.value}.` : 'Every unit already has an invoice for this month.')
const pay = (invoice: Invoice) => run(() => api<Invoice>(`/fees/invoices/${invoice.id}/payments`, { method: 'POST', body: payment }),
  (r) => {
    paying.value = null
    payment.amount_rm = ''
    payment.reference = ''
    return `${r.unit}: payment recorded. ${STATUS[r.status]}, RM ${r.balance_rm} left.`
  })
const saveEmail = (invoice: Invoice) => run(() => api(`/fees/units/${invoice.unit}/billing-email`, { method: 'POST', body: { billing_email: billingEmail.value || null } }),
  () => {
    emailFor.value = null
    return `${invoice.unit}: billing email saved.`
  })
const remind = () => run(() => api<{ sent: number, failed: number, no_email: number }>('/fees/remind', { method: 'POST' }),
  r => `Reminders: ${r.sent} sent, ${r.failed} failed (tried again next time), ${r.no_email} units without a billing email.`)
const saveRules = () => run(() => api('/fees/settings', { method: 'POST', body: rules }), () => 'Fee settings saved.')

async function downloadCsv() {
  try {
    const file = await api<Blob>('/fees/export.csv', { query: { period: period.value }, responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = `hunione-fees-${period.value}.csv`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (e) {
    error.value = errorMessage(e, 'Could not make the CSV file.')
  }
}
function startPay(invoice: Invoice) {
  paying.value = paying.value === invoice.id ? null : invoice.id
  payment.amount_rm = invoice.balance_rm
}
function startEmail(invoice: Invoice) {
  emailFor.value = emailFor.value === invoice.id ? null : invoice.id
  billingEmail.value = invoice.billing_email ?? ''
}
const share = (part: number) => summary.value?.units_billed ? `${(100 * part / summary.value.units_billed).toFixed(1)}%` : '0%'
const rm = (value: string) => `RM ${Number(value).toLocaleString('en-MY', { minimumFractionDigits: 2 })}`
</script>

<template>
  <section class="fees">
    <div class="page-head">
      <div>
        <h1>Maintenance fees</h1>
        <p class="hint">Monthly invoices per unit and the payments the office receives. Online payment is not part of HuniOne.</p>
      </div>
      <div class="buttons">
        <label class="field">Month <input v-model="period" type="month" aria-label="Month"></label>
        <button type="button" :disabled="busy" @click="issue"><FlowIcon name="plus" />Issue invoices</button>
        <button type="button" class="secondary" :disabled="busy" @click="remind"><FlowIcon name="mail" />Send due reminders</button>
        <button type="button" class="secondary" @click="downloadCsv"><FlowIcon name="clipboard" />Download CSV</button>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <template v-if="summary">
      <div class="tiles">
        <div class="card tile"><span class="hint">Billed ({{ summary.units_billed }} units)</span><strong>{{ rm(summary.billed_rm) }}</strong></div>
        <div class="card tile"><span class="hint">Collected</span><strong class="good">{{ rm(summary.collected_rm) }}</strong></div>
        <div class="card tile"><span class="hint">Outstanding (tunggakan)</span><strong class="late">{{ rm(summary.outstanding_rm) }}</strong></div>
        <div class="card tile"><span class="hint">Collection rate (by amount)</span><strong>{{ summary.collection_rate === null ? '–' : `${summary.collection_rate}%` }}</strong></div>
      </div>
      <div v-if="summary.units_billed" class="card">
        <h2>Units by payment</h2>
        <div class="stack" role="img" :aria-label="`${summary.paid} paid, ${summary.partial} partly paid, ${summary.unpaid} unpaid`">
          <span class="paid" :style="{ width: share(summary.paid) }" :title="`Paid: ${summary.paid}`" />
          <span class="partial" :style="{ width: share(summary.partial) }" :title="`Partly paid: ${summary.partial}`" />
          <span class="unpaid" :style="{ width: share(summary.unpaid) }" :title="`Unpaid: ${summary.unpaid}`" />
        </div>
        <p class="legend">
          <span><i class="paid" />Paid {{ summary.paid }}</span>
          <span><i class="partial" />Partly paid {{ summary.partial }}</span>
          <span><i class="unpaid" />Unpaid {{ summary.unpaid }}</span>
          <span v-for="b in summary.by_block" :key="b.block" class="hint">{{ areaLabel }} {{ b.block }}: {{ rm(b.collected_rm) }} of {{ rm(b.billed_rm) }}</span>
        </p>
      </div>
      <p v-else class="card hint">No invoices for {{ period }} yet. Press "Issue invoices" (RM {{ summary.settings.monthly_fee_rm }} per unit).</p>
    </template>

    <div class="paper">
      <form class="filters" @submit.prevent="load">
        <select v-model="filters.status" aria-label="Status"><option value="">All invoices</option><option v-for="(label, key) in STATUS" :key="key" :value="key">{{ label }}</option></select>
        <select v-model="filters.block" :aria-label="areaLabel"><option value="">All {{ areaLabel.toLowerCase() }}s</option><option v-for="code in areaCodes" :key="code" :value="code">{{ areaLabel }} {{ code }}</option></select>
        <input v-model="filters.q" maxlength="10" placeholder="Unit, e.g. A-12" aria-label="Unit">
        <button type="submit" class="secondary"><FlowIcon name="search" />Find</button>
      </form>
      <table>
        <thead><tr><th>Unit</th><th>Amount</th><th>Paid</th><th>Balance</th><th>Status</th><th>Billing email</th><th /></tr></thead>
        <tbody>
          <template v-for="i in invoices" :key="i.id">
            <tr>
              <td data-label="Unit">{{ i.unit }}</td>
              <td data-label="Amount">{{ rm(i.amount_rm) }}</td>
              <td data-label="Paid">{{ rm(i.paid_rm) }}</td>
              <td data-label="Balance">{{ rm(i.balance_rm) }}</td>
              <td data-label="Status"><span class="chip" :class="'fee-' + i.status">{{ STATUS[i.status] }}</span></td>
              <td data-label="Billing email">{{ i.billing_email ?? '–' }}</td>
              <td class="actions">
                <button v-if="i.status !== 'paid'" type="button" class="secondary" @click="startPay(i)">Record payment</button>
                <button type="button" class="secondary" @click="startEmail(i)">Email</button>
              </td>
            </tr>
            <tr v-if="paying === i.id" class="inline-form">
              <td colspan="7">
                <form class="filters" @submit.prevent="pay(i)">
                  <label class="field">Amount (RM) <input v-model="payment.amount_rm" inputmode="decimal" required pattern="\d+(\.\d{1,2})?"></label>
                  <label class="field">Paid on <input v-model="payment.paid_on" type="date" required></label>
                  <label class="field">Method
                    <select v-model="payment.method"><option value="transfer">Bank transfer</option><option value="cash">Cash</option><option value="cheque">Cheque</option><option value="card">Card</option></select>
                  </label>
                  <label class="field">Receipt / reference <input v-model="payment.reference" maxlength="60"></label>
                  <button type="submit" :disabled="busy">Save payment</button>
                </form>
              </td>
            </tr>
            <tr v-if="emailFor === i.id" class="inline-form">
              <td colspan="7">
                <form class="filters" @submit.prevent="saveEmail(i)">
                  <label class="field">Owner's billing email (reminders go here; empty = none)
                    <input v-model="billingEmail" type="email" maxlength="255" placeholder="owner@example.com">
                  </label>
                  <button type="submit" :disabled="busy">Save email</button>
                </form>
              </td>
            </tr>
          </template>
          <tr v-if="!invoices.length"><td colspan="7" class="empty">No invoices here.</td></tr>
        </tbody>
      </table>
      <PageNav v-model:page="pager.page" v-model:page-size="pager.size" :total="pager.total" label="Invoices" :sizes="LIST_SIZES" />
    </div>

    <form v-if="user?.role === 'admin'" class="card filters" @submit.prevent="saveRules">
      <h2>Fee settings (admin)</h2>
      <label class="field">Monthly fee (RM) <input v-model="rules.monthly_fee_rm" inputmode="decimal" required></label>
      <label class="field">Reminder day <input v-model.number="rules.reminder_day" type="number" min="1" max="28" required></label>
      <label class="field">Payment cutoff day <input v-model.number="rules.cutoff_day" type="number" min="1" max="28" required></label>
      <label class="field">Follow-up hour (day after cutoff) <input v-model.number="rules.followup_hour" type="number" min="0" max="23" required></label>
      <button type="submit" class="secondary" :disabled="busy">Save settings</button>
    </form>
    <p v-else class="hint">Fee {{ summary ? rm(summary.settings.monthly_fee_rm) : '' }} · reminder on day {{ rules.reminder_day }} · cutoff day {{ rules.cutoff_day }} · follow-up {{ rules.followup_hour }}:00 the next day.</p>
  </section>
</template>

<style scoped>
.fees { display: grid; gap: var(--gap); }
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--gap); }
.tile { display: grid; gap: 4px; }
.tile strong { font-size: clamp(22px, 2vw, 30px); font-weight: 800; }
.good { color: var(--success); }
.late { color: var(--red); }
.stack { display: flex; gap: 2px; height: 18px; border-radius: 4px; overflow: hidden; background: var(--soft); }
.stack span { display: block; min-width: 0; }
.paid { background: #15803d; }
.partial { background: #d97706; }
.unpaid { background: #b91c1c; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 14px; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }
.fee-paid { background: #dcfce7; color: #166534; }
.fee-partial { background: #fef3c7; color: #92400e; }
.fee-unpaid { background: #fee2e2; color: #991b1b; }
.actions { display: flex; gap: 6px; justify-content: end; flex-wrap: wrap; }
.inline-form td { background: var(--soft); }
.filters { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; }
.field { display: grid; gap: 4px; font-size: 14px; }
@container workspace (max-width: 860px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
