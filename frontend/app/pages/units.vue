<script setup lang="ts">
// Staff and admin: unit history (FR-38, improvement guide item 11). Every ticket reported from one unit, newest
// first: where the problem was, who is responsible, the repair note and the status. Joined reports link to the main
// building ticket. Repeated problems (same type within 90 days) are flagged. No names or past residents' messages.
definePageMeta({ roles: ['staff', 'admin'] })

interface HistoryRow {
  id: number
  ticket: string
  reported_at: string
  closed_at: string | null
  type: string | null
  urgency: string | null
  where: string
  responsibility: string
  status: string
  main_ticket: { id: number, ticket: string } | null
  repair_note: string | null
  reopened: number
  feedback: Feedback | null
  repeated: boolean
}
interface History { unit: string, block: string, tickets: HistoryRow[] }

const { areaLabel } = usePropertyAreas()
const api = useApi()
const route = useRoute()
const unit = ref(String(route.query.unit ?? ''))
const history = ref<History | null>(null)
const error = ref('')
const loading = ref(false)
const repeats = computed(() => history.value?.tickets.filter(t => t.repeated).length ?? 0)

async function search() {
  const value = unit.value.trim().toUpperCase()
  if (!value) return
  loading.value = true
  error.value = ''
  try {
    history.value = await api<History>(`/units/${encodeURIComponent(value)}/history`)
    await navigateTo({ query: { unit: value } }, { replace: true })
  } catch (e) {
    history.value = null
    error.value = errorMessage(e, 'Could not load this unit.')
  } finally {
    loading.value = false
  }
}
onMounted(() => { if (unit.value) search() })
</script>

<template>
  <section class="units">
    <div class="page-head">
      <div>
        <h1>Unit history</h1>
        <p class="hint">Every ticket reported from one unit. Only the facts of each case – no names or past residents' messages.</p>
      </div>
    </div>
    <form class="card filters" role="search" @submit.prevent="search">
      <input v-model="unit" maxlength="10" placeholder="Unit, e.g. A-12-03" aria-label="Unit number">
      <button type="submit" :disabled="loading || !unit.trim()"><FlowIcon name="search" />Show history</button>
    </form>
    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <div v-if="history" class="paper">
      <div class="paper-head">
        <h2>{{ history.unit }} · {{ areaLabel }} {{ history.block }} · {{ history.tickets.length }} ticket{{ history.tickets.length === 1 ? '' : 's' }}</h2>
        <span v-if="repeats" class="chip u-emergency"><FlowIcon name="history" />{{ repeats }} repeated problem tickets – check the cause</span>
      </div>
      <p v-if="!history.tickets.length" class="hint empty">No tickets from this unit yet.</p>
      <table v-else>
        <thead><tr><th>Ticket</th><th>Reported</th><th>Problem and place</th><th>Responsibility</th><th>Repair note</th><th>Status</th></tr></thead>
        <tbody>
          <tr v-for="t in history.tickets" :key="t.id" :class="{ repeated: t.repeated }">
            <td data-label="Ticket">
              <NuxtLink :to="`/complaints/${t.id}`">{{ t.ticket }}</NuxtLink>
              <span v-if="t.main_ticket" class="hint"> → joined to
                <NuxtLink :to="`/complaints/${t.main_ticket.id}`">{{ t.main_ticket.ticket }}</NuxtLink></span>
            </td>
            <td data-label="Reported">{{ malaysiaTime(t.reported_at) }}</td>
            <td data-label="Problem">
              <span class="capitalize">{{ t.type ?? 'Not sorted' }}</span><template v-if="t.urgency"> · {{ t.urgency }}</template><br>
              <span class="hint">{{ t.where }}</span>
              <span v-if="t.repeated" class="chip u-emergency small">Repeated</span>
            </td>
            <td data-label="Responsibility">{{ t.responsibility }}</td>
            <td data-label="Repair note">{{ t.repair_note ?? '–' }}</td>
            <td data-label="Status">
              {{ STATUS_LABELS[t.status] ?? t.status }}
              <template v-if="t.closed_at"><br><span class="hint">{{ malaysiaTime(t.closed_at) }}</span></template>
              <template v-if="t.reopened"><br><span class="fb-not_fixed">Reopened {{ t.reopened }}×</span></template>
              <template v-if="t.feedback"><br><span :class="'fb-' + t.feedback">{{ FEEDBACK_LABELS[t.feedback] }}</span></template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.units { display: grid; gap: var(--gap); }
.filters input { flex: 1 1 220px; max-width: 320px; }
tr.repeated td:first-child { box-shadow: inset 3px 0 0 var(--red); }
.small { font-size: 14px; padding: 2px 6px; margin-left: 6px; }
</style>
