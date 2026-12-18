<script setup lang="ts">
// Ticket page (FR-21b, FR-22, FR-23). Design: docs/WORKFLOWS.md, section 3.
// Resident text is shown with {{ }} only. Never use v-html with resident text.
// key: a link to another ticket (a joined report) loads that ticket, not the same page again.
definePageMeta({ roles: ['staff', 'admin'], key: route => route.fullPath })

interface Ticket {
  id: number
  ticket: string
  text: string
  text_en: string | null // FR-51: English for staff when the resident wrote Mandarin or Tamil
  language: 'zh' | 'ta' | null
  input_kind: 'text' | 'voice' | 'video'
  has_media: boolean
  unit: string | null
  block: string | null
  has_photo: boolean
  source: string
  logged_by: string | null
  can_message: boolean // false: logged by staff, no Telegram chat (call the person back)
  created_at: string
  due_at: string | null
  overdue: boolean
  closed_at: string | null
  status: string
  feedback: Feedback | null // FR-33: the resident's answer to "is it fixed?"
  feedback_at: string | null
  reopened: number
  owner_id: number | null // FR-37: the responsible staff member
  escalated_at: string | null
  same_as: { id: number, ticket: string } | null // FR-30: this report was joined to that ticket
  also_reported: { id: number, ticket: string, unit: string | null, source: string, created_at: string, text: string, text_en: string | null }[]
  ai: {
    type: string | null
    urgency: Urgency | null
    location: string | null
    request_type: string | null
    suggested_route: string | null
    reason: string | null
    emergency_rules: string[]
  }
  route: string | null
  route_reasons: string[]
  rule_quoted: string | null
  draft_reply: string | null
  job_note: string | null
  jobs: { id: number, status: string, company: string, trade: string, contractor_note: string | null, has_photo: boolean }[]
  timeline: { at: string, event: string, detail: string | null, by: string }[]
}
interface Sent { ticket: string, status: string, sent_to_resident: boolean, others_told?: number, contractor_emails?: number }
interface Company { id: number, name: string, trade: string, suggested: boolean }

const route = useRoute()
const { areaLabel } = usePropertyAreas()
const api = useApi()
const id = Number(route.params.id)
const ticket = ref<Ticket | null>(null)
const photoUrl = ref('')
const mediaUrl = ref('') // FR-52: the resident's voice note or video, played from memory
const error = ref('')
const message = ref('')
const busy = ref(false)
const reply = ref('')
const staffMessage = ref('')
const closeNote = ref('')
const companies = ref<Company[]>([])
const assignTo = ref<number | null>(null)
const assignNote = ref('')
const jobPhotos = ref<Record<number, string>>({})
// FR-37: the responsible staff member and escalation to the managers
interface StaffAccount { id: number, email: string, role: string }
const staffAccounts = ref<StaffAccount[]>([])
const ownerId = ref<number | null>(null)
const escalateReason = ref('')

async function post(label: string, path: string, body: object) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api<{ emailed?: boolean }>(`/complaints/${id}/${path}`, { method: 'POST', body })
    message.value = label + (result.emailed ? ' They were emailed.' : '')
    escalateReason.value = ''
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please try again.')
  } finally {
    busy.value = false
  }
}
const saveOwner = () => post(ownerId.value ? 'Responsible staff saved.' : 'Nobody is responsible now.',
  'owner', { staff_id: ownerId.value })
const escalateNow = () => post('Escalated. The managers were emailed.', 'escalate', { reason: escalateReason.value })

const finished = computed(() => ['closed', 'rejected'].includes(ticket.value?.status ?? ''))
const waiting = computed(() => ticket.value?.status === 'waiting_approval')
const linked = computed(() => ticket.value?.status === 'linked')
// Residents the bot can reach about this ticket: its own reporter (if on Telegram) and the joined reports (FR-30).
const onTelegram = computed(() => !ticket.value ? 0
  : (ticket.value.can_message ? 1 : 0) + ticket.value.also_reported.filter(a => a.source === 'telegram').length)
const ACTIVE_JOBS = ['assigned', 'accepted', 'in_progress']
// Same checks as the server (POST /complaints/:id/assign); the server decides in the end.
const canAssign = computed(() => {
  const t = ticket.value
  return !!t && !finished.value && !waiting.value && !linked.value && t.status !== 'auto_replied'
    && t.ai.location !== 'own_unit' && !t.jobs.some(job => ACTIVE_JOBS.includes(job.status))
})

async function load() {
  try {
    ticket.value = await api<Ticket>(`/complaints/${id}`)
    ownerId.value = ticket.value.owner_id
    if (!staffAccounts.value.length) staffAccounts.value = await api<StaffAccount[]>('/office/staff')
    if (waiting.value && !reply.value) reply.value = ticket.value.draft_reply ?? ''
    if (ticket.value.has_photo && !photoUrl.value) {
      // The photo is behind the staff login, so it is fetched with the cookie and shown from memory.
      const blob = await api<Blob>(`/complaints/${id}/photo`, { responseType: 'blob' })
      photoUrl.value = URL.createObjectURL(blob)
    }
    if (ticket.value.has_media && !mediaUrl.value) {
      const blob = await api<Blob>(`/complaints/${id}/media`, { responseType: 'blob' })
      mediaUrl.value = URL.createObjectURL(blob)
    }
    for (const job of ticket.value.jobs) {
      if (job.has_photo) {
        const blob = await api<Blob>(`/complaints/${id}/jobs/${job.id}/photo`, { responseType: 'blob' })
        if (jobPhotos.value[job.id]) URL.revokeObjectURL(jobPhotos.value[job.id]!)
        jobPhotos.value[job.id] = URL.createObjectURL(blob)
      }
    }
    if (canAssign.value && !companies.value.length) {
      companies.value = await api<Company[]>(`/complaints/${id}/companies`)
      assignTo.value = companies.value[0]?.id ?? null
    }
  } catch (e) {
    error.value = errorMessage(e, 'Could not load this ticket.')
  }
}

async function act(label: string, path: string, body: object, confirmText?: string) {
  if (confirmText && !window.confirm(confirmText)) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api<Sent>(`/complaints/${id}/${path}`, { method: 'POST', body })
    message.value = `${label}. ${result.sent_to_resident
      ? 'The resident was told on Telegram.'
      : ticket.value?.can_message
        ? 'Saved, but the Telegram message could not be sent.'
        : 'Saved. This ticket was logged by staff, so nothing is sent on Telegram: call the person back.'}`
      + (result.others_told ? ` ${result.others_told} other resident${result.others_told > 1 ? 's' : ''} who reported the same problem ${result.others_told > 1 ? 'were' : 'was'} told too.` : '')
      + (result.contractor_emails === undefined ? ''
        : result.contractor_emails ? ` The contractor was emailed (${result.contractor_emails} login${result.contractor_emails > 1 ? 's' : ''}).`
          : ' No contractor email could be sent (no verified login with a real address), so phone the company.')
    staffMessage.value = ''
    closeNote.value = ''
    assignNote.value = ''
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please try again.')
  } finally {
    busy.value = false
  }
}

const approve = () => act('Approved', 'decision', { approve: true, reply: reply.value },
  'Send this reply to the resident and approve the request?')
const reject = () => act('Rejected', 'decision', { approve: false, reply: reply.value },
  'Send this reply to the resident and reject the request?')
const sendMessage = () => act('Message sent', 'message', { text: staffMessage.value })
const assign = () => act('Contractor assigned', 'assign', { company_id: assignTo.value, note: assignNote.value || null })
const close = () => act('Ticket closed', 'close', { note: closeNote.value || null },
  ticket.value?.can_message ? 'Close this ticket? The resident will be told.' : 'Close this ticket?')

// FR-30: the AI joined a report to the wrong ticket -> it becomes a ticket of its own again.
async function unlink(reportId: number, reportTicket: string) {
  if (!window.confirm(`Unlink ${reportTicket}? It becomes a ticket of its own, and the resident is told.`)) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    await api(`/complaints/${reportId}/unlink`, { method: 'POST' })
    message.value = `${reportTicket} is a ticket of its own again.`
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please try again.')
  } finally {
    busy.value = false
  }
}

onMounted(load)
onBeforeUnmount(() => {
  if (photoUrl.value) URL.revokeObjectURL(photoUrl.value)
  if (mediaUrl.value) URL.revokeObjectURL(mediaUrl.value)
  Object.values(jobPhotos.value).forEach(url => URL.revokeObjectURL(url))
})
</script>

<template>
  <section class="ticket-page">
    <p><NuxtLink to="/"><FlowIcon name="left" /> All tickets</NuxtLink></p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <p v-if="!ticket && !error" class="hint" role="status">Loading ticket…</p>
    <template v-if="ticket">
      <header class="ticket-head">
        <h1>{{ ticket.ticket }}</h1>
        <UrgencyBadge :level="ticket.ai.urgency" />
        <span class="chip" :class="'s-' + ticket.status">{{ STATUS_LABELS[ticket.status] ?? ticket.status }}</span>
        <span v-if="ticket.overdue" class="chip u-emergency">OVERDUE</span>
        <span v-if="ticket.reopened && !['closed', 'rejected'].includes(ticket.status)" class="chip u-emergency">REOPENED</span>
        <span v-if="ticket.escalated_at && !finished" class="chip u-emergency">ESCALATED</span>
        <span v-if="ticket.also_reported.length" class="chip reports">Reported by {{ ticket.also_reported.length + 1 }} residents</span>
      </header>

      <p v-if="ticket.ai.urgency === 'emergency' && !finished && !linked" class="error" role="alert">
        <strong>Emergency.</strong> Call the guardhouse and {{ ticket.ai.type === 'lift' ? 'lift rescue' : 'emergency services' }} first. HuniOne only records the report.
      </p>

      <div v-if="linked && ticket.same_as" class="card linked-note">
        <h2>Joined to {{ ticket.same_as.ticket }}</h2>
        <p class="hint">
          The AI found this is the same common-area problem as
          <NuxtLink :to="`/complaints/${ticket.same_as.id}`">{{ ticket.same_as.ticket }}</NuxtLink>.
          Work on that ticket: this resident gets all its updates and it closes with it.
        </p>
        <button type="button" class="secondary" :disabled="busy" @click="unlink(ticket.id, ticket.ticket)">
          Not the same problem – unlink
        </button>
      </div>

      <div class="grid">
        <div class="card">
          <h2><FlowIcon name="ticket" />Complaint</h2>
          <p v-if="ticket.input_kind !== 'text' || ticket.language" class="kind">
            <span v-if="ticket.input_kind !== 'text'" class="chip">{{ INPUT_LABELS[ticket.input_kind] }} – written down by AI</span>
            <span v-if="ticket.language" class="chip">{{ LANGUAGE_LABELS[ticket.language] }}</span>
          </p>
          <template v-if="ticket.language">
            <p class="complaint-text">{{ ticket.text_en ?? 'Not translated yet – the translation failed. Ask a colleague who reads it.' }}</p>
            <details class="original"><summary>Original ({{ LANGUAGE_LABELS[ticket.language] }})</summary><p class="complaint-text">{{ ticket.text }}</p></details>
          </template>
          <p v-else class="complaint-text">{{ ticket.text }}</p>
          <img v-if="photoUrl" :src="photoUrl" alt="Photo sent by the resident" class="photo">
          <video v-if="mediaUrl && ticket.input_kind === 'video'" :src="mediaUrl" controls playsinline preload="metadata" class="photo" />
          <audio v-else-if="mediaUrl" :src="mediaUrl" controls preload="metadata" class="voice" />
          <dl class="facts">
            <dt>Unit</dt><dd>
              <template v-if="ticket.unit">{{ ticket.unit }} ({{ areaLabel }} {{ ticket.block }}) ·
                <NuxtLink :to="`/units?unit=${ticket.unit}`">unit history</NuxtLink></template>
              <template v-else>Common area / not given</template>
            </dd>
            <dt>Came by</dt><dd>{{ SOURCE_LABELS[ticket.source] ?? ticket.source }}<template v-if="ticket.logged_by"> – {{ ticket.logged_by }}</template></dd>
            <dt>Received</dt><dd>{{ malaysiaTime(ticket.created_at) }}</dd>
            <dt>Due</dt><dd :class="{ overdue: ticket.overdue }">{{ ticket.overdue ? 'OVERDUE – ' : '' }}{{ malaysiaTime(ticket.due_at) }}</dd>
            <dt v-if="ticket.closed_at">Closed</dt><dd v-if="ticket.closed_at">{{ malaysiaTime(ticket.closed_at) }}</dd>
            <template v-if="ticket.feedback">
              <dt>Resident feedback</dt>
              <dd :class="'fb-' + ticket.feedback">{{ FEEDBACK_LABELS[ticket.feedback] }} ({{ malaysiaTime(ticket.feedback_at) }})</dd>
            </template>
            <template v-if="ticket.reopened">
              <dt>Reopened</dt>
              <dd class="fb-not_fixed">{{ ticket.reopened }}× – the resident said it was not fixed (see the timeline)</dd>
            </template>
          </dl>
        </div>

        <div class="card">
          <h2><FlowIcon name="spark" />AI result and route</h2>
          <dl class="facts">
            <dt>Type</dt><dd>{{ ticket.ai.type ?? '–' }}</dd>
            <dt>Location</dt><dd>{{ ticket.ai.location ? LOCATION_LABELS[ticket.ai.location] : '–' }}</dd>
            <dt>Request</dt><dd>{{ ticket.ai.request_type ?? '–' }}</dd>
            <dt>AI suggested</dt><dd>{{ ticket.ai.suggested_route ? ROUTE_LABELS[ticket.ai.suggested_route] : '–' }}</dd>
            <dt>Final route</dt><dd><strong>{{ ticket.route ? ROUTE_LABELS[ticket.route] : '–' }}</strong> (decided by code)</dd>
            <dt>AI reason</dt><dd>{{ ticket.ai.reason ?? '–' }}</dd>
            <dt v-if="ticket.ai.emergency_rules.length">Emergency rules</dt>
            <dd v-if="ticket.ai.emergency_rules.length">{{ ticket.ai.emergency_rules.join(', ') }}</dd>
          </dl>
          <template v-if="ticket.route_reasons.length">
            <h3>Why this route</h3>
            <ul class="reasons">
              <li v-for="r in ticket.route_reasons" :key="r">{{ reasonLabel(r) }}</li>
            </ul>
          </template>
          <p v-if="ticket.rule_quoted" class="rule"><FlowIcon name="clipboard" /> {{ ticket.rule_quoted }}</p>
          <p v-if="ticket.job_note" class="hint">Job note: {{ ticket.job_note }}</p>
        </div>
      </div>

      <div v-if="ticket.also_reported.length" class="card">
        <h2>Also reported by ({{ ticket.also_reported.length }})</h2>
        <p class="hint">The AI joined these reports of the same problem to this ticket. Every update and the closing
          message go to these residents too. Unlink a report if it is a different problem.</p>
        <ul class="also-list">
          <li v-for="a in ticket.also_reported" :key="a.id">
            <NuxtLink :to="`/complaints/${a.id}`">{{ a.ticket }}</NuxtLink>
            · {{ a.unit ?? 'No unit' }} · {{ malaysiaTime(a.created_at) }}
            <span v-if="a.source !== 'telegram'" class="chip">logged by staff</span>
            <p class="complaint-text">{{ a.text_en ?? a.text }}</p>
            <button type="button" class="secondary" :disabled="busy || finished" @click="unlink(a.id, a.ticket)">Unlink</button>
          </li>
        </ul>
      </div>

      <div v-if="waiting" class="card action">
        <h2><FlowIcon name="clipboard" />Decision needed</h2>
        <p v-if="ticket.can_message" class="hint">The AI wrote this draft. Edit it, then approve or reject. Only this text is sent to the resident.</p>
        <p v-else class="hint">The AI wrote this draft. This ticket was logged by staff, so nothing is sent on Telegram: read the final text to the person when you call back.</p>
        <textarea v-model="reply" rows="5" maxlength="1000" aria-label="Reply to the resident" />
        <div class="buttons">
          <button type="button" :disabled="busy || !reply.trim()" @click="approve">Approve and send</button>
          <button type="button" class="danger-button" :disabled="busy || !reply.trim()" @click="reject">Reject and send</button>
        </div>
      </div>

      <div v-else-if="ticket.status === 'auto_replied'" class="card">
        <h2>Sent automatically</h2>
        <p class="sent">{{ ticket.draft_reply }}</p>
        <p class="hint">The resident can type /staff {{ ticket.ticket }} if this did not help.</p>
      </div>

      <div v-else-if="ticket.draft_reply && ['approved', 'rejected'].includes(ticket.status)" class="card">
        <h2>Reply sent ({{ ticket.status }} by staff)</h2>
        <p class="sent">{{ ticket.draft_reply }}</p>
      </div>

      <div v-else-if="ticket.draft_reply && !finished" class="card">
        <h2>AI draft (not sent)</h2>
        <p class="hint">Suggested wording only. {{ ticket.can_message ? 'Use it in "Message the resident" if it helps.' : 'Use it when you call the person back.' }}</p>
        <p class="sent">{{ ticket.draft_reply }}</p>
      </div>

      <div v-if="!finished && !linked" class="card action owner-card">
        <h2><FlowIcon name="account" />Responsible staff and escalation</h2>
        <p class="hint">One staff member follows this case up, also while a contractor works on it.</p>
        <form class="inline" @submit.prevent="saveOwner">
          <select v-model="ownerId" aria-label="Responsible staff">
            <option :value="null">Nobody yet</option>
            <option v-for="s in staffAccounts" :key="s.id" :value="s.id">{{ s.email }}{{ s.role === 'admin' ? ' (manager)' : '' }}</option>
          </select>
          <button type="submit" class="secondary" :disabled="busy || ownerId === ticket.owner_id">Save</button>
        </form>
        <form class="inline" @submit.prevent="escalateNow">
          <input v-model="escalateReason" maxlength="500" placeholder="Why does a manager need to step in?" aria-label="Escalation reason">
          <button type="submit" class="danger-button" :disabled="busy || escalateReason.trim().length < 3"><FlowIcon name="siren" />Escalate</button>
        </form>
        <p v-if="ticket.escalated_at" class="hint">Escalated {{ malaysiaTime(ticket.escalated_at) }} – see the timeline for who was told.</p>
      </div>

      <form v-if="canAssign" class="card action" @submit.prevent="assign">
        <h2><FlowIcon name="briefcase" />Send a JMB panel contractor</h2>
        <p class="hint">Common-area work only. Companies for this type of problem are listed first (★).</p>
        <select v-model="assignTo" aria-label="Contractor company" required>
          <option v-for="c in companies" :key="c.id" :value="c.id">
            {{ c.suggested ? '★ ' : '' }}{{ c.name }} ({{ c.trade }})
          </option>
        </select>
        <textarea v-model="assignNote" rows="2" maxlength="500" placeholder="Job note for the contractor (optional)" aria-label="Job note" />
        <button type="submit" :disabled="busy || !assignTo">Assign contractor</button>
      </form>
      <p v-else-if="ticket.ai.location === 'own_unit' && !finished" class="hint">
        Inside the unit: the owner's own contractor does this work (Rule 7.1), so no JMB contractor is assigned.
      </p>

      <div v-if="!finished && !waiting && !linked" class="grid">
        <form v-if="onTelegram" class="card action" @submit.prevent="sendMessage">
          <h2>{{ onTelegram > 1 ? `Message all ${onTelegram} residents on Telegram` : 'Message the resident' }}</h2>
          <p v-if="!ticket.can_message" class="hint">The first report was logged by staff: call that person back yourself.</p>
          <textarea v-model="staffMessage" rows="4" maxlength="1000" aria-label="Message to the resident" />
          <button type="submit" :disabled="busy || !staffMessage.trim()">Send on Telegram</button>
        </form>
        <div v-else class="card">
          <h2>No Telegram chat</h2>
          <p class="hint">
            {{ SOURCE_LABELS[ticket.source] ?? ticket.source }}. It is not linked to a Telegram account, so the bot cannot
            message anyone about it. Call the person back (their number stays in the office's own records, not in HuniOne).
          </p>
        </div>
        <form class="card action" @submit.prevent="close">
          <h2>Close the ticket</h2>
          <p class="hint">After the work is checked. {{ ticket.can_message ? 'The resident is told; the note is optional.' : 'Nothing is sent on Telegram for this ticket.' }}</p>
          <textarea v-model="closeNote" rows="2" maxlength="1000" aria-label="Note for the resident" />
          <button type="submit" :disabled="busy">Close ticket</button>
        </form>
      </div>

      <div v-if="ticket.jobs.length" class="card">
        <h2>Contractor jobs</h2>
        <div v-for="job in ticket.jobs" :key="job.id" class="job-line">
          <p>
            <strong>{{ job.company }}</strong> ({{ job.trade }}) – {{ JOB_LABELS[job.status] ?? job.status }}
          </p>
          <p v-if="job.contractor_note" class="sent">{{ job.contractor_note }}</p>
          <img v-if="jobPhotos[job.id]" :src="jobPhotos[job.id]" alt="Photo of the finished work" class="photo">
          <p v-if="job.status === 'done'" class="hint">Check the work, then close the ticket.</p>
        </div>
      </div>

      <div class="card">
        <h2><FlowIcon name="history" />Timeline</h2>
        <ol class="timeline">
          <li v-for="(item, index) in ticket.timeline" :key="index">
            <span class="when">{{ malaysiaTime(item.at) }}</span>
            <strong>{{ item.event.replaceAll('_', ' ') }}</strong> by {{ item.by }}
            <span v-if="item.detail" class="hint"> – {{ item.detail }}</span>
          </li>
        </ol>
      </div>
    </template>
  </section>
</template>

<style scoped>
.owner-card .inline { display: flex; gap: 8px; flex-wrap: wrap; }
.owner-card .inline > :first-child { flex: 1 1 260px; }
.kind { display: flex; gap: 6px; margin: 0 0 6px; }
.original summary { cursor: pointer; color: var(--muted); font-size: 14px; }
.voice { display: block; width: 100%; max-width: 420px; margin: 8px 0; }
</style>
