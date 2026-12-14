<script setup lang="ts">
// Admin: the audit log (FR-25). Read-only: who viewed or changed what, and when.
// Residents are shown by unit only. Opening this page is itself recorded.
definePageMeta({ roles: ['admin'] })

interface AuditRow { id: number, created_at: string, actor_type: string, actor: string, action: string, target: string | null }

const ACTORS = ['resident', 'staff', 'contractor', 'admin', 'system']
const api = useApi()
const rows = ref<AuditRow[]>([])
const filters = reactive({ actor_type: '', action: '', target: '' })
const error = ref('')

async function load() {
  try {
    const query: Record<string, string> = {}
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) query[key] = value.trim()
    }
    rows.value = await api<AuditRow[]>('/audit', { query })
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the audit log. Check the filters.')
  }
}

function clearFilters() {
  Object.assign(filters, { actor_type: '', action: '', target: '' })
  load()
}

onMounted(load)
</script>

<template>
  <section>
    <h1>Audit log</h1>
    <p class="hint">Every view and action, newest first (last 200). Nobody can change or delete these rows.</p>

    <form class="filters" @submit.prevent="load">
      <select v-model="filters.actor_type" aria-label="Who" @change="load">
        <option value="">Anyone</option>
        <option v-for="a in ACTORS" :key="a" :value="a">{{ a }}</option>
      </select>
      <input v-model="filters.action" maxlength="50" placeholder="Action, e.g. view_complaint" aria-label="Action">
      <input v-model="filters.target" maxlength="50" placeholder="Target, e.g. complaint:347" aria-label="Target">
      <button type="submit">Filter</button>
      <button type="button" class="secondary" @click="clearFilters">Clear</button>
    </form>

    <p v-if="error" class="error">{{ error }}</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>When</th><th>Who</th><th>Role</th><th>Action</th><th>Target</th></tr></thead>
        <tbody>
          <tr v-for="row in rows" :key="row.id">
            <td>{{ malaysiaTime(row.created_at) }}</td>
            <td>{{ row.actor }}</td>
            <td>{{ row.actor_type }}</td>
            <td>{{ row.action.replaceAll('_', ' ') }}</td>
            <td>{{ row.target ?? '–' }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="5" class="hint">No rows.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
