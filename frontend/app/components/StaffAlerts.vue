<script setup lang="ts">
// Only staff and admins mount this component. Fetch fresh data when opening the list.
const api = useApi()
const panel = ref<HTMLDialogElement>()
const loading = ref(false)
const error = ref('')
const rows = ref<TicketRow[]>([])
const summary = useState<Summary | null>('ticketSummary', () => null)

async function showAlerts() {
  panel.value?.showModal()
  loading.value = true
  error.value = ''
  try {
    const [active, totals] = await Promise.all([
      api<TicketRow[]>('/complaints', { query: { tab: 'active' } }),
      api<Summary>('/complaints/summary'),
    ])
    rows.value = active.filter(row => row.overdue || row.urgency === 'emergency')
    summary.value = totals
  } catch (e) {
    error.value = errorMessage(e, 'Could not load urgent tickets.')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <button class="icon-button bell" aria-label="Emergencies and overdue tickets" title="Emergencies and overdue tickets" @click="showAlerts">
    <FlowIcon name="siren" /><span v-if="summary?.emergency || summary?.overdue" />
  </button>
  <dialog ref="panel" aria-labelledby="alerts-title">
    <div class="page-head">
      <h2 id="alerts-title">Needs attention</h2>
      <button class="icon-button" aria-label="Close alerts" @click="panel?.close()"><FlowIcon name="x" /></button>
    </div>
    <p v-if="loading" role="status">Checking open tickets…</p>
    <p v-else-if="error" class="error" role="alert">{{ error }}</p>
    <p v-else-if="!rows.length" class="hint">No emergencies or overdue tickets in the current queue.</p>
    <template v-else>
      <NuxtLink v-for="row in rows" :key="row.id" :to="'/complaints/' + row.id" class="alert" @click="panel?.close()">
        <UrgencyBadge :level="row.urgency" />
        <span>{{ row.ticket }} · {{ row.overdue ? 'Overdue' : 'Due in ' + dueText(row.due_at, false) }}
          <small>{{ row.preview }}</small>
        </span>
        <FlowIcon name="right" />
      </NuxtLink>
    </template>
  </dialog>
</template>

<style scoped>
.bell { position: relative; }
.bell span { position: absolute; top: 6px; right: 6px; background: #ec565a; border: 2px solid var(--panel); border-radius: 50%; width: 11px; height: 11px; }
.bell .icon { width: 22px; height: 22px; }
.alert { display: grid; align-items: center; grid-template-columns: auto 1fr auto; gap: 12px; padding: 14px 0; border-top: 1px solid var(--line); }
.alert small { display: block; font-size: 14px; color: var(--muted); font-weight: 400; }
</style>
