<script setup lang="ts">
// JMB contractor job list (FR-24). Design: docs/WORKFLOWS.md 4.1. Only for logins with role "contractor".
// The server only returns this contractor's company's jobs, with the unit/area and job note:
// no resident names, phone numbers or Telegram ids. Owner-appointed contractors have no login (WORKFLOWS.md 4.2).
definePageMeta({ roles: ['contractor'] })

interface Job {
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
const jobs = ref<Job[]>([])
const notes = reactive<Record<number, string>>({})
const files = reactive<Record<number, File | null>>({})
const error = ref('')
const message = ref('')
const busy = ref<number | null>(null)
const showFinished = ref(false)

const openJobs = computed(() => jobs.value.filter(job => job.next_step))
const finishedJobs = computed(() => jobs.value.filter(job => !job.next_step))

async function load() {
  try {
    jobs.value = await api<Job[]>('/jobs')
  } catch (e) {
    error.value = errorMessage(e, 'Could not load your jobs.')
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

let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  load()
  timer = setInterval(load, 60_000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <section>
    <h1>My jobs</h1>
    <p class="hint">Jobs from the JMB management office. Only your company's jobs are shown. You also get an email when
      the office assigns a new job; for an emergency the office will phone you too.</p>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="message" class="ok">{{ message }}</p>

    <p v-if="!openJobs.length" class="card hint">No open jobs. New jobs appear here when the office assigns them.</p>

    <article v-for="job in openJobs" :key="job.id" class="card job-card" :class="{ 'job-emergency': job.urgency === 'emergency' }">
      <header class="ticket-head">
        <h2>{{ job.ticket }}</h2>
        <span class="chip" :class="`u-${job.urgency}`">{{ job.urgency ?? '–' }}</span>
        <span class="chip status">{{ JOB_LABELS[job.status] ?? job.status }}</span>
        <span v-if="job.overdue" class="chip u-emergency">OVERDUE</span>
      </header>
      <dl class="facts">
        <dt>Where</dt><dd>{{ job.where }}</dd>
        <dt>Type</dt><dd>{{ job.type ?? '–' }}</dd>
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
          {{ BUTTON[job.next_step!] }}
        </button>
      </form>
    </article>

    <p v-if="finishedJobs.length">
      <button type="button" class="secondary" @click="showFinished = !showFinished">
        {{ showFinished ? 'Hide' : 'Show' }} finished jobs ({{ finishedJobs.length }})
      </button>
    </p>
    <div v-if="showFinished && finishedJobs.length" class="table-wrap">
    <table>
      <thead><tr><th>Ticket</th><th>Where</th><th>Status</th><th>Your note</th><th>Updated</th></tr></thead>
      <tbody>
        <tr v-for="job in finishedJobs" :key="job.id">
          <td>{{ job.ticket }}</td>
          <td>{{ job.where }}</td>
          <td>{{ JOB_LABELS[job.status] ?? job.status }}</td>
          <td>{{ job.contractor_note ?? '–' }}</td>
          <td>{{ malaysiaTime(job.updated_at) }}</td>
        </tr>
      </tbody>
    </table>
    </div>
  </section>
</template>
