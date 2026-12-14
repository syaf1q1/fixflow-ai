<script setup lang="ts">
// Staff ticket monitoring screen (FR-21, FR-21a). Design: docs/WORKFLOWS.md, section 3.
// The order comes from the server (backend/app/sla.py): emergencies, then overdue, then the soonest due time.
// Resident text is shown with {{ }} only (it escapes HTML). Never use v-html with resident text.
definePageMeta({ roles: ['staff', 'admin'] })

type Tab = 'active' | 'approval' | 'staff' | 'auto_replied' | 'closed'
const TABS: { value: Tab, label: string }[] = [
  { value: 'active', label: 'All open' },
  { value: 'approval', label: 'Needs approval' },
  { value: 'staff', label: 'Staff tickets' },
  { value: 'auto_replied', label: 'Auto-replied' },
  { value: 'closed', label: 'Closed' },
]
const REFRESH_SECONDS = 30

const api = useApi()
const tab = ref<Tab>('active')
const filters = reactive({ urgency: '', type: '', block: '', status: '', q: '' })
const rows = ref<TicketRow[]>([])
const summary = ref<Summary | null>(null)
const error = ref('')
const loading = ref(false)
const updatedAt = ref<number | null>(null)
const now = ref(Date.now())

async function load() {
  loading.value = true
  try {
    const query: Record<string, string> = { tab: tab.value }
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) query[key] = value.trim()
    }
    ;[rows.value, summary.value] = await Promise.all([
      api<TicketRow[]>('/complaints', { query }),
      api<Summary>('/complaints/summary'),
    ])
    error.value = ''
    updatedAt.value = Date.now()
    now.value = Date.now()
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the tickets. Is the backend running?')
  } finally {
    loading.value = false
  }
}

function showTab(value: Tab, urgency = '') {
  tab.value = value
  filters.urgency = urgency
  load()
}

function clearFilters() {
  Object.assign(filters, { urgency: '', type: '', block: '', status: '', q: '' })
  load()
}

let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  load()
  timer = setInterval(load, REFRESH_SECONDS * 1000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <section>
    <h1>Tickets</h1>

    <div v-if="summary" class="tiles">
      <button type="button" class="tile" @click="showTab('active')">
        <span class="count">{{ summary.open }}</span> Open
      </button>
      <button type="button" class="tile danger" :class="{ quiet: !summary.emergency }" @click="showTab('active', 'emergency')">
        <span class="count">{{ summary.emergency }}</span> Emergency
      </button>
      <button type="button" class="tile warn" :class="{ quiet: !summary.waiting_approval }" @click="showTab('approval')">
        <span class="count">{{ summary.waiting_approval }}</span> Waiting approval
      </button>
      <button type="button" class="tile danger" :class="{ quiet: !summary.overdue }" @click="showTab('active')">
        <span class="count">{{ summary.overdue }}</span> Overdue
      </button>
      <button type="button" class="tile" @click="showTab('auto_replied')">
        <span class="count">{{ summary.auto_replied_today }}</span> Auto-replied today
      </button>
    </div>

    <nav class="tabs" aria-label="Ticket lists">
      <button v-for="t in TABS" :key="t.value" type="button" :class="{ active: tab === t.value }" @click="showTab(t.value)">
        {{ t.label }}
      </button>
      <NuxtLink to="/renovations" class="tab-link">Renovations →</NuxtLink>
    </nav>

    <form class="filters" @submit.prevent="load">
      <select v-model="filters.urgency" aria-label="Urgency" @change="load">
        <option value="">Any urgency</option>
        <option value="emergency">Emergency</option>
        <option value="high">High</option>
        <option value="normal">Normal</option>
        <option value="low">Low</option>
      </select>
      <select v-model="filters.type" aria-label="Type" @change="load">
        <option value="">Any type</option>
        <option v-for="t in ['plumbing', 'electrical', 'lift', 'security', 'cleanliness', 'facilities', 'noise', 'renovation', 'other']" :key="t" :value="t">{{ t }}</option>
      </select>
      <select v-model="filters.block" aria-label="Block" @change="load">
        <option value="">Any block</option>
        <option value="A">Block A</option>
        <option value="B">Block B</option>
      </select>
      <select v-model="filters.status" aria-label="Status" @change="load">
        <option value="">Any status</option>
        <option v-for="(label, value) in STATUS_LABELS" :key="value" :value="value">{{ label }}</option>
      </select>
      <input v-model="filters.q" type="search" maxlength="100" placeholder="FF-000123 or words" aria-label="Search">
      <button type="submit">Search</button>
      <button type="button" class="secondary" @click="clearFilters">Clear</button>
    </form>

    <p v-if="error" class="error">{{ error }}</p>
    <p class="hint">
      {{ rows.length }} ticket(s). Updates every {{ REFRESH_SECONDS }} seconds<template v-if="updatedAt">
        – last at {{ new Date(updatedAt).toLocaleTimeString('en-MY') }}</template>.
      <span v-if="loading">Loading…</span>
    </p>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Ticket</th><th>Age</th><th>Due</th><th>Urgency</th><th>Type</th><th>Where</th>
            <th>Complaint</th><th>Route</th><th>Status</th><th>Assigned</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.id" :class="{ 'row-emergency': row.urgency === 'emergency', 'row-overdue': row.overdue }">
            <td><NuxtLink :to="`/complaints/${row.id}`">{{ row.ticket }}</NuxtLink></td>
            <td>{{ ageText(row.created_at, now) }}</td>
            <td :class="{ overdue: row.overdue }">{{ dueText(row.due_at, row.overdue, now) }}</td>
            <td><span class="chip" :class="`u-${row.urgency}`">{{ row.urgency ?? '–' }}</span></td>
            <td>{{ row.type ?? '–' }}</td>
            <td>{{ row.unit }}<span v-if="row.location" class="hint"> · {{ LOCATION_LABELS[row.location] ?? row.location }}</span></td>
            <td class="preview">{{ row.preview }}<span v-if="row.has_photo" title="Has a photo"> 📷</span></td>
            <td>{{ row.route ? ROUTE_LABELS[row.route] ?? row.route : '–' }}</td>
            <td>{{ STATUS_LABELS[row.status] ?? row.status }}</td>
            <td>{{ row.company ?? '–' }}</td>
          </tr>
          <tr v-if="!rows.length && !loading">
            <td colspan="10" class="hint">No tickets here.</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
