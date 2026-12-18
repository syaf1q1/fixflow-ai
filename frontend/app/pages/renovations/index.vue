<script setup lang="ts">
// Renovation applications from /renovate (FR-26, FR-27). Design: docs/WORKFLOWS.md, section 4.2.
// The owner's own contractor has no login: the JMB gives a permit, checks the house rules and records the deposit.
// Resident text is shown with {{ }} only (it escapes HTML). Never use v-html with resident text.
definePageMeta({ roles: ['staff', 'admin'] })

interface Application {
  id: number
  number: string
  unit: string
  block: string
  work: string | null
  contractor: string
  workers: number
  start_date: string
  end_date: string
  days: number
  code_problems: string[]
  ai_summary: string | null
  status: string
  permit_no: string | null
  deposit_paid: boolean
  created_at: string
  reviewed_by: string | null
}
interface PermitCheck extends Application { valid_today: boolean, reason: string }
interface Sent { number: string, status: string, permit_no?: string | null, sent_to_resident: boolean }

const STATUS: Record<string, string> = {
  waiting_approval: 'Waiting approval',
  approved: 'Approved – permit given',
  in_progress: 'Work in progress',
  rejected: 'Rejected',
  completed: 'Inspected',
  deposit_refunded: 'Deposit refunded',
}
const FILTERS = [
  { value: '', label: 'All' },
  { value: 'waiting_approval', label: 'Waiting approval' },
  { value: 'approved', label: 'Approved' },
  { value: 'completed', label: 'Inspected' },
  { value: 'deposit_refunded', label: 'Refunded' },
  { value: 'rejected', label: 'Rejected' },
]

const { areaLabel } = usePropertyAreas()
const api = useApi()
const apps = ref<Application[]>([])
// Server-side pages (backend/app/paging.py). A new filter or search starts again at page 1.
const pager = reactive({ page: 1, size: 25, total: 0 })
watch(() => [pager.page, pager.size].join(), () => load())
function restart() {
  if (pager.page === 1) load()
  else pager.page = 1  // the watch above loads
}
const status = ref('')
const search = ref('')
const permit = ref('')
const permitResult = ref<PermitCheck | null>(null)
const permitError = ref('')
const notes = reactive<Record<number, string>>({})
const thinking = reactive<Record<number, boolean>>({})
const error = ref('')
const message = ref('')
const busy = ref(false)

function date(value: string): string {
  return new Date(`${value}T00:00:00`).toLocaleDateString('en-MY', { day: 'numeric', month: 'short', year: 'numeric' })
}

async function load() {
  try {
    const query: Record<string, string> = {}
    if (status.value) query.status = status.value
    if (search.value.trim()) query.q = search.value.trim()
    const result = await api<Paged<Application>>('/renovations', { query: { ...query, page: pager.page, page_size: pager.size } })
    apps.value = result.items
    pager.total = result.total
    error.value = ''
    // The AI summary is written the first time staff open an application (one at a time, in the background).
    for (const app of apps.value.filter(a => a.status === 'waiting_approval' && !a.ai_summary)) {
      thinking[app.id] = true
      api<{ ai_summary: string | null }>(`/renovations/${app.id}/summary`, { method: 'POST' })
        .then((result) => { app.ai_summary = result.ai_summary })
        .catch(() => undefined)
        .finally(() => { thinking[app.id] = false })
    }
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the renovation applications.')
  }
}

async function act(app: Application, path: string, body: object | undefined, label: string, confirmText?: string) {
  if (confirmText && !window.confirm(confirmText)) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api<Sent>(`/renovations/${app.id}/${path}`, { method: 'POST', body })
    message.value = `${app.number}: ${label}${result.permit_no ? ` – permit ${result.permit_no}` : ''}.`
      + ('sent_to_resident' in result
        ? (result.sent_to_resident ? ' The owner was told on Telegram.' : ' Saved, but the Telegram message could not be sent.')
        : '')
    notes[app.id] = ''
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please try again.')
  } finally {
    busy.value = false
  }
}

const approve = (app: Application) => act(app, 'decision', { approve: true, reason: notes[app.id] || null }, 'approved',
  `Approve ${app.number}? The owner gets the permit number on Telegram.`)
const reject = (app: Application) => act(app, 'decision', { approve: false, reason: notes[app.id] }, 'rejected',
  `Reject ${app.number}? The owner gets your reason on Telegram.`)
const deposit = (app: Application, paid: boolean) => act(app, 'deposit', { paid }, paid ? 'deposit marked paid' : 'deposit marked not paid')
const complete = (app: Application) => act(app, 'complete', undefined, 'inspection done',
  `Mark ${app.number} inspected? Check the common areas are clean and undamaged first (Rule 1.3).`)
const refund = (app: Application) => act(app, 'refund', undefined, 'deposit refund approved',
  `Approve the deposit refund for ${app.number}?`)

async function checkPermit() {
  permitResult.value = null
  permitError.value = ''
  try {
    permitResult.value = await api<PermitCheck>(`/renovations/permit/${encodeURIComponent(permit.value.trim())}`)
  } catch (e) {
    permitError.value = errorMessage(e, 'Could not check this permit.')
  }
}

onMounted(load)
</script>

<template>
  <section>
    <form class="card permit-check" @submit.prevent="checkPermit">
      <div class="page-head">
        <h2><FlowIcon name="security" />Guardhouse permit check</h2>
        <div class="filters">
          <input v-model="permit" maxlength="20" required placeholder="PMT-000008" aria-label="Permit number">
          <button type="submit">Check permit</button>
        </div>
      </div>
      <p v-if="permitError" class="error" role="alert">{{ permitError }}</p>
      <div v-if="permitResult" :class="permitResult.valid_today ? 'ok' : 'error'">
        <strong>{{ permitResult.valid_today ? '✔ Can work today' : '✖ Cannot work today' }}</strong> – {{ permitResult.reason }}<br>
        {{ permitResult.permit_no }} · Unit {{ permitResult.unit }} · {{ permitResult.contractor }} ·
        at most {{ permitResult.workers }} workers · {{ date(permitResult.start_date) }} to {{ date(permitResult.end_date) }}
      </div>
    </form>

    <div class="paper">
      <form class="paper-head" @submit.prevent="restart">
        <h1>Renovations</h1>
        <input v-model="search" type="search" maxlength="50" placeholder="Application, permit or unit" aria-label="Search">
        <button type="submit"><FlowIcon name="search" />Search</button>
        <button type="button" class="secondary" @click="search = ''; restart()">Clear</button>
      </form>
      <nav class="tabs" aria-label="Application lists">
        <button v-for="f in FILTERS" :key="f.value" type="button" :class="{ active: status === f.value }"
                :aria-pressed="status === f.value" @click="status = f.value; restart()">
          {{ f.label }}
        </button>
      </nav>
    </div>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>
    <p v-if="!apps.length" class="card empty"><FlowIcon name="hammer" />No applications here.</p>

    <article v-for="app in apps" :key="app.id" class="card reno-card">
      <header class="ticket-head">
        <h2><FlowIcon name="hammer" />{{ app.number }}</h2>
        <span class="chip" :class="'s-' + app.status">{{ STATUS[app.status] ?? app.status }}</span>
        <span v-if="app.permit_no" class="chip u-low">Permit {{ app.permit_no }}</span>
        <span v-if="app.permit_no" class="chip" :class="app.deposit_paid ? 'u-low' : 'u-high'">
          Deposit {{ app.deposit_paid ? 'paid' : 'not paid' }}
        </span>
      </header>

      <div class="grid">
        <div>
          <p class="complaint-text">{{ app.work }}</p>
          <dl class="facts">
            <dt>Unit</dt><dd>{{ app.unit }} ({{ areaLabel }} {{ app.block }})</dd>
            <dt>Contractor</dt><dd>{{ app.contractor }} (owner's own, no login)</dd>
            <dt>Dates</dt><dd>{{ date(app.start_date) }} to {{ date(app.end_date) }} ({{ app.days }} days)</dd>
            <dt>Workers</dt><dd>{{ app.workers }}</dd>
            <dt>Applied</dt><dd>{{ malaysiaTime(app.created_at) }}</dd>
            <dt v-if="app.reviewed_by">Decided by</dt><dd v-if="app.reviewed_by">{{ app.reviewed_by }}</dd>
          </dl>
        </div>
        <div>
          <h3><FlowIcon name="clipboard" />House rules 1.2, 1.4 and 1.5</h3>
          <p v-if="!app.code_problems.length" class="hint">Dates and crew size meet the rules.</p>
          <ul v-else class="reasons"><li v-for="p in app.code_problems" :key="p">{{ p }}</li></ul>
          <h3><FlowIcon name="spark" />AI summary for staff review</h3>
          <p v-if="app.ai_summary" class="sent">{{ app.ai_summary }}</p>
          <p v-else-if="thinking[app.id]" class="hint">The AI is writing a summary…</p>
          <p v-else class="hint">No AI summary.</p>
        </div>
      </div>

      <div v-if="app.status === 'waiting_approval'" class="action">
        <textarea v-model="notes[app.id]" rows="2" maxlength="1000"
                  placeholder="Reason (needed to reject) or a note for the owner (optional when approving)"
                  aria-label="Reason or note for the owner" />
        <div class="buttons">
          <button type="button" :disabled="busy" @click="approve(app)">Approve and send permit</button>
          <button type="button" class="danger-button" :disabled="busy || !notes[app.id]?.trim()" @click="reject(app)">
            Reject and send reason
          </button>
        </div>
      </div>
      <div v-else-if="['approved', 'in_progress', 'completed'].includes(app.status)" class="buttons">
        <button type="button" class="secondary" :disabled="busy" @click="deposit(app, !app.deposit_paid)">
          Mark deposit {{ app.deposit_paid ? 'not paid' : 'paid' }}
        </button>
        <button v-if="app.status !== 'completed'" type="button" :disabled="busy" @click="complete(app)">
          Work finished – common areas inspected
        </button>
        <button v-else type="button" :disabled="busy || !app.deposit_paid" @click="refund(app)">
          Approve deposit refund
        </button>
      </div>
    </article>
    <PageNav v-model:page="pager.page" v-model:page-size="pager.size" :total="pager.total" label="Renovations"
             :sizes="LIST_SIZES" class="card" />
  </section>
</template>
