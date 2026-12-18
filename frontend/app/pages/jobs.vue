<script setup lang="ts">
// JMB contractor job list (FR-24). Design: docs/WORKFLOWS.md 4.1. Only for logins with role "contractor".
// The server only returns this contractor's company's jobs, with the unit/area and job note:
// no resident names, phone numbers or Telegram ids. Owner-appointed contractors have no login (WORKFLOWS.md 4.2).
definePageMeta({ roles: ['contractor'] })

interface Job {
  property?: string // FR-44: which property the job is in
  id: number
  ticket: string
  status: string
  next_step: 'accepted' | 'in_progress' | 'done' | null
  type: string | null
  urgency: Urgency | null
  where: string
  job_note: string | null
  contractor_note: string | null
  has_photo: boolean
  reported_at: string
  due_at: string // the office's due time, from the urgency (emergency 1 h, high 24 h, normal 3 days, low 7 days)
  overdue: boolean
  updated_at: string
}

const BUTTON: Record<string, string> = { accepted: 'Accept job', in_progress: 'Start work', done: 'Mark as done' }
const MAX_PHOTO = 5 * 1024 * 1024

const api = useApi()
// Open and finished jobs are two server-side lists, each with its own pages (backend/app/paging.py).
const open = reactive({ rows: [] as Job[], total: 0, page: 1, size: 10 })
const finished = reactive({ rows: [] as Job[], total: 0, page: 1, size: 10 })
const notes = reactive<Record<number, string>>({})
const files = reactive<Record<number, File | null>>({})
const error = ref('')
const message = ref('')
const busy = ref<number | null>(null)
const showFinished = ref(false)
const ready = ref(false)

const openJobs = computed(() => open.rows)
const finishedJobs = computed(() => finished.rows)

async function load() {
  try {
    const ask = (state: string, list: typeof open) =>
      api<Paged<Job>>('/jobs', { query: { state, page: list.page, page_size: list.size } })
    const [openPage, finishedPage] = await Promise.all([ask('open', open), ask('finished', finished)])
    Object.assign(open, { rows: openPage.items, total: openPage.total })
    Object.assign(finished, { rows: finishedPage.items, total: finishedPage.total })
  } catch (e) {
    error.value = errorMessage(e, 'Could not load your jobs.')
  } finally {
    ready.value = true
  }
}

function pickPhoto(job: Job, event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] ?? null
  error.value = ''
  if (file && file.size > MAX_PHOTO) {
    error.value = 'The photo is too big (5 MB at most).'
    files[job.id] = null
    return
  }
  files[job.id] = file
}

async function step(job: Job) {
  if (!job.next_step) return
  busy.value = job.id
  error.value = ''
  message.value = ''
  try {
    const photo = files[job.id]
    if (job.next_step === 'done' && photo) {
      // The photo goes first, so "done" is only sent once the photo is saved.
      await api(`/jobs/${job.id}/photo`, { method: 'POST', body: photo, headers: { 'Content-Type': photo.type } })
    }
    const body = { status: job.next_step, note: job.next_step === 'done' ? notes[job.id] : null }
    const result = await api<{ ticket: string, status: string, sent_to_resident: boolean }>(
      `/jobs/${job.id}/status`, { method: 'POST', body })
    message.value = `${result.ticket}: ${JOB_LABELS[result.status] ?? result.status}.`
      + (result.sent_to_resident ? ' The resident was told.' : '')
    notes[job.id] = ''
    files[job.id] = null
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please try again.')
  } finally {
    busy.value = null
  }
}

// Another page or page size: reload (the open/finished choice stays).
watch(() => [open.page, open.size, finished.page, finished.size].join(), load)

let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  load()
  timer = setInterval(load, 60_000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>My jobs <span class="chip">{{ open.total }} open</span></h1>
        <p class="hint">Your company’s assignments from the JMB. The office emails new jobs and calls for emergencies.</p>
      </div>
      <button v-if="finished.total" type="button" class="secondary" :aria-expanded="showFinished" @click="showFinished = !showFinished">
        <FlowIcon name="history" />{{ showFinished ? 'Hide' : 'Show' }} finished jobs ({{ finished.total }})
      </button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <div v-if="showFinished && finishedJobs.length" class="paper records">
      <div class="paper-head"><h2>Finished jobs</h2></div>
      <table>
        <thead><tr><th>Ticket</th><th>Where</th><th>Status</th><th>Your note</th><th>Updated</th></tr></thead>
        <tbody>
          <tr v-for="job in finishedJobs" :key="job.id">
            <td data-label="Ticket">{{ job.ticket }}</td>
            <td data-label="Location">{{ job.where }}</td>
            <td data-label="Status">{{ JOB_LABELS[job.status] ?? job.status }}</td>
            <td data-label="Your note">{{ job.contractor_note ?? '–' }}</td>
            <td data-label="Updated">{{ malaysiaTime(job.updated_at) }}</td>
          </tr>
        </tbody>
      </table>
      <PageNav v-model:page="finished.page" v-model:page-size="finished.size" :total="finished.total"
               label="Finished jobs" :sizes="LIST_SIZES" />
    </div>

    <p v-if="!ready" role="status" class="hint">Loading jobs…</p>
    <div v-else-if="!openJobs.length && !error" class="card empty">
      <FlowIcon name="briefcase" /><h2>No open jobs</h2>
      <p>New assignments from the management office will appear here.</p>
    </div>

    <article v-for="job in openJobs" :key="job.id" class="card job-card" :class="{ 'job-emergency': job.urgency === 'emergency' }">
      <header class="ticket-head">
        <h2><FlowIcon name="briefcase" />{{ job.ticket }}</h2>
        <UrgencyBadge :level="job.urgency" />
        <span class="chip" :class="'s-' + job.status">{{ JOB_LABELS[job.status] ?? job.status }}</span>
        <span v-if="job.overdue" class="chip u-emergency">OVERDUE</span>
      </header>
      <dl class="facts">
        <dt v-if="job.property">Property</dt><dd v-if="job.property">{{ job.property }}</dd>
        <dt>Location</dt><dd>{{ job.where }}</dd>
        <dt>Type</dt><dd class="capitalize">{{ job.type ?? '–' }}</dd>
        <dt>Job</dt><dd>{{ job.job_note ?? '–' }}</dd>
        <dt>Due by</dt><dd :class="{ overdue: job.overdue }">{{ job.overdue ? 'OVERDUE – ' : '' }}{{ malaysiaTime(job.due_at) }}</dd>
        <dt>Reported</dt><dd>{{ malaysiaTime(job.reported_at) }}</dd>
      </dl>

      <form class="action" @submit.prevent="step(job)">
        <template v-if="job.next_step === 'done'">
          <label class="form">What did you fix?
            <textarea v-model="notes[job.id]" rows="3" maxlength="1000" required />
          </label>
          <label class="form">Photo of the finished work (optional, JPEG or PNG, at most 5 MB)
            <input type="file" accept="image/jpeg,image/png" @change="pickPhoto(job, $event)">
          </label>
        </template>
        <button type="submit" :disabled="busy === job.id || (job.next_step === 'done' && !notes[job.id]?.trim())">
          <FlowIcon :name="job.next_step === 'done' ? 'check' : 'right'" />
          {{ busy === job.id ? 'Saving…' : BUTTON[job.next_step!] }}
        </button>
      </form>
    </article>
    <PageNav v-if="ready" v-model:page="open.page" v-model:page-size="open.size" :total="open.total"
             label="Open jobs" :sizes="LIST_SIZES" class="card" />
  </section>
</template>
