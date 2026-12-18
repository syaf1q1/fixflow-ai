<script setup lang="ts">
// Admin: website accounts (FR-20). A new account gets an email link to verify and choose a password,
// so the admin never knows anyone's password. "Edit email" (FR-31) sends the same kind of link to the new address;
// the account cannot log in until it is opened. The backend checks the admin role on every request.
import type { Role } from '~/composables/useAuth'

definePageMeta({ roles: ['admin'] })

interface UserRow {
  id: number
  email: string
  role: Role
  company: string | null
  properties: string | null
  can_change: boolean
  email_verified: boolean
  locked: boolean
  created_at: string
  active: boolean
}
interface Company { id: number, name: string, trade: string }

const api = useApi()
const { user: me } = useAuth()
const users = ref<UserRow[]>([])
// Server-side pages (backend/app/paging.py). Accounts by role, then email.
const pager = reactive({ page: 1, size: 25, total: 0 })
watch(() => [pager.page, pager.size].join(), () => load())
const companies = ref<Company[]>([])
const form = reactive({ email: '', role: 'staff' as Role, company_id: null as number | null, property_id: null as number | null })
const { state: propertyState, load: loadProperties } = useProperty()
const properties = computed(() => propertyState.value.properties.filter(p => p.active && !p.archived_at))
const needsProperty = computed(() => form.role === 'staff' || form.role === 'admin')
onMounted(async () => {
  if (!propertyState.value.properties.length) await loadProperties()
  form.property_id = propertyState.value.current?.id ?? null
})
const message = ref('')
const error = ref('')
const busy = ref(false)
const showInvite = ref(false)
const isDev = import.meta.dev
const editing = ref<number | null>(null)
const newEmail = ref('')

async function load() {
  try {
    const [accounts, list] = await Promise.all([
      api<Paged<UserRow>>('/users', { query: { page: pager.page, page_size: pager.size } }),
      api<Company[]>('/users/companies'),
    ])
    users.value = accounts.items
    pager.total = accounts.total
    companies.value = list
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the accounts.')
  }
}

async function invite() {
  message.value = ''
  error.value = ''
  busy.value = true
  try {
    const body = { email: form.email, role: form.role, company_id: form.role === 'contractor' ? form.company_id : null,
      property_id: needsProperty.value ? form.property_id : null }
    const created = await api<UserRow>('/users', { method: 'POST', body })
    message.value = `Account created. A verification email was sent to ${created.email}.`
    form.email = ''
    form.company_id = null
    showInvite.value = false
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not create the account. Check the email and role.')
  } finally {
    busy.value = false
  }
}

const DONE = {
  resend: (e: string) => `New link sent to ${e}.`,
  unlock: (e: string) => `${e} is unlocked.`,
  deactivate: (e: string) => `${e} is deactivated: logged out now and cannot log in. Their history is kept.`,
  reactivate: (e: string) => `${e} is back on – a link to choose a new password was sent.`,
  remove: (e: string) => `${e} removed.`,
}
// FR-46: JMB admins handle staff and contractor logins; JMB admin and manager accounts only the management company.
const canChange = (u: UserRow) => u.can_change // decided by the server (its own property only, never yourself)
async function act(row: UserRow, action: keyof typeof DONE) {
  if (action === 'deactivate' && !window.confirm(`Deactivate ${row.email}? They are logged out at once and cannot log in. Their history is kept.`)) return
  if (action === 'remove' && !window.confirm(`Remove ${row.email}? The account is deleted. If tickets or payments name it, `
    + 'only its email is wiped so the history stays. This cannot be undone.')) return
  message.value = ''
  error.value = ''
  try {
    await api(`/users/${row.id}/${action}`, { method: 'POST' })
    message.value = DONE[action](row.email)
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'That did not work.')
  }
}

function startEdit(row: UserRow) {
  message.value = ''
  error.value = ''
  editing.value = row.id
  newEmail.value = row.email
}

async function saveEmail(row: UserRow) {
  message.value = ''
  error.value = ''
  busy.value = true
  try {
    const changed = await api<UserRow>(`/users/${row.id}/email`, { method: 'POST', body: { email: newEmail.value } })
    message.value = `Email changed. ${changed.email} must open the link we sent before this account can log in again.`
    editing.value = null
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not change the email.')
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section>
    <div class="page-head">
      <h1>Accounts</h1>
      <button class="secondary" aria-controls="invite" :aria-expanded="showInvite" @click="showInvite = !showInvite">
        <FlowIcon :name="showInvite ? 'x' : 'plus'" />{{ showInvite ? 'Cancel' : 'Add an account' }}
      </button>
    </div>

    <form v-if="showInvite" id="invite" class="card form" @submit.prevent="invite">
      <h2><FlowIcon name="mail" />Invite a team member</h2>
      <label>Email <input v-model="form.email" type="email" required maxlength="255"></label>
      <label>Role
        <select v-model="form.role">
          <option value="staff">Staff (management office)</option>
          <option value="contractor">Contractor (JMB panel company)</option>
          <template v-if="me?.role === 'manager'">
            <option value="admin">JMB admin (one property)</option>
            <option value="manager">HQ Management (every property)</option>
          </template>
        </select>
      </label>
      <label v-if="needsProperty">Property
        <select v-model="form.property_id" required>
          <option :value="null" disabled>Choose a property</option>
          <option v-for="p in properties" :key="p.id" :value="p.id">{{ p.name }}</option>
        </select>
      </label>
      <label v-if="form.role === 'contractor'">Company
        <select v-model="form.company_id" required>
          <option :value="null" disabled>Choose a panel company</option>
          <option v-for="c in companies" :key="c.id" :value="c.id">{{ c.name }} ({{ c.trade }})</option>
        </select>
      </label>
      <p class="hint">The invitation link lets them verify their email and choose a password. It expires in 48 hours.
        <a v-if="isDev" href="http://localhost:8025" target="_blank" rel="noopener noreferrer">Open Mailpit</a>
      </p>
      <button type="submit" :disabled="busy">Send invitation</button>
    </form>

    <p v-if="message" class="ok" role="status">{{ message }}</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <div class="paper records">
      <table aria-label="Team accounts">
        <thead>
          <tr><th>Email</th><th>Role</th><th>Property</th><th>Company</th><th>Email verified</th><th>Status</th><th /></tr>
        </thead>
        <tbody>
          <tr v-for="u in users" :key="u.id">
            <td data-label="Email">
              <form v-if="editing === u.id" class="edit-email" @submit.prevent="saveEmail(u)">
                <input v-model="newEmail" type="email" required maxlength="255" aria-label="New email" autocomplete="off">
                <button type="submit" :disabled="busy">Save</button>
                <button type="button" class="secondary" @click="editing = null">Cancel</button>
              </form>
              <template v-else>{{ u.email }}</template>
            </td>
            <td data-label="Role"><span class="capitalize">{{ u.role }}</span></td>
            <td data-label="Property">{{ u.role === 'manager' ? 'Every property' : u.properties ?? '–' }}</td>
            <td data-label="Company">{{ u.company ?? '–' }}</td>
            <td data-label="Verified">{{ u.email_verified ? 'Yes' : 'Not yet' }}</td>
            <td data-label="Status"><span class="chip" :class="{ 'u-emergency': u.locked || !u.active }">{{ !u.active ? 'Inactive' : u.locked ? 'Locked' : 'Active' }}</span></td>
            <td class="account-actions">
              <button v-if="!u.email_verified && u.active && canChange(u)" class="secondary" type="button" @click="act(u, 'resend')">Resend link</button>
              <button v-if="u.locked && canChange(u)" class="secondary" type="button" @click="act(u, 'unlock')">Unlock</button>
              <button v-if="canChange(u) && editing !== u.id && u.active" class="secondary" type="button" @click="startEdit(u)">Edit email</button>
              <template v-if="canChange(u) && !u.email.endsWith('@removed.invalid')">
                <button v-if="u.active" class="secondary" type="button" @click="act(u, 'deactivate')">Deactivate account</button>
                <button v-else class="secondary" type="button" @click="act(u, 'reactivate')">Reactivate account</button>
                <button class="secondary danger-text" type="button" @click="act(u, 'remove')">Remove</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
      <PageNav v-model:page="pager.page" v-model:page-size="pager.size" :total="pager.total" label="Accounts" :sizes="LIST_SIZES" />
    </div>
  </section>
</template>

<style scoped>
#invite { grid-template-columns: repeat(auto-fit, minmax(min(220px,100%), 1fr)); }
#invite :is(h2, p) { grid-column: 1/-1; }
#invite button { justify-self: start; }
.account-actions button { margin: 3px; }
.edit-email { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.edit-email input { flex: 1 1 220px; min-width: 0; }
.danger-text { color: var(--red); }
</style>
