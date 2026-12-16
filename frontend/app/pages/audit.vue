<script setup lang="ts">
// Admin: the audit log (FR-25). Read-only: who viewed or changed what, and when.
// Residents are shown by unit only. Opening this page is itself recorded.
definePageMeta({ roles: ['admin'] })

interface AuditRow { id: number, created_at: string, actor_type: string, actor: string, action: string, target: string | null }

const ACTORS = ['resident', 'staff', 'contractor', 'admin', 'system']
const api = useApi()
const rows = ref<AuditRow[]>([])
// Server-side pages (backend/app/paging.py). A new filter or search starts again at page 1.
const pager = reactive({ page: 1, size: 25, total: 0 })
watch(() => [pager.page, pager.size].join(), () => load())
function restart() {
  if (pager.page === 1) load()
  else pager.page = 1  // the watch above loads
}
const filters = reactive({ actor_type: '', action: '', target: '' })
const error = ref('')

async function load() {
  try {
    const query: Record<string, string> = {}
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) query[key] = value.trim()
    }
    const result = await api<Paged<AuditRow>>('/audit', { query: { ...query, page: pager.page, page_size: pager.size } })
    rows.value = result.items
    pager.total = result.total
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the audit log. Check the filters.')
  }
}

function clearFilters() {
  Object.assign(filters, { actor_type: '', action: '', target: '' })
  restart()
}

onMounted(load)
</script>

<template>
  <section>
    <div>
      <h1>Audit log</h1>
      <p class="hint">Newest views and actions first, page by page. Entries are read-only.</p>
    </div>

    <form class="card filters" @submit.prevent="restart">
      <select v-model="filters.actor_type" aria-label="Who" @change="restart">
        <option value="">Anyone</option>
        <option v-for="a in ACTORS" :key="a" :value="a">{{ a }}</option>
      </select>
      <input v-model="filters.action" maxlength="50" placeholder="Action, e.g. view_complaint" aria-label="Action">
      <input v-model="filters.target" maxlength="50" placeholder="Target, e.g. complaint:347" aria-label="Target">
      <button type="submit"><FlowIcon name="filter" />Filter</button>
      <button type="button" class="secondary" @click="clearFilters">Clear</button>
    </form>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="paper records">
      <table>
        <thead><tr><th>When</th><th>Who</th><th>Role</th><th>Action</th><th>Target</th></tr></thead>
        <tbody>
          <tr v-for="row in rows" :key="row.id">
            <td data-label="When">{{ malaysiaTime(row.created_at) }}</td>
            <td data-label="Who">{{ row.actor }}</td>
            <td data-label="Role"><span class="chip capitalize">{{ row.actor_type }}</span></td>
            <td data-label="Action">{{ row.action.replaceAll('_', ' ') }}</td>
            <td data-label="Target">{{ row.target ?? '–' }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="5" class="empty">No matching activity.</td></tr>
        </tbody>
      </table>
      <PageNav v-model:page="pager.page" v-model:page-size="pager.size" :total="pager.total" label="Audit log" :sizes="LIST_SIZES" />
    </div>
  </section>
</template>
