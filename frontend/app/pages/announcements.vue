<script setup lang="ts">
// Staff and admin: announcements to the residents of the chosen property (FR-49). Each resident linked to the bot
// gets it on Telegram; residents can read the latest five with /announcements. Day 11: a category, a preview of the
// Telegram message before sending, an optional later sending time, and "Delivered" per announcement.
// Rules: backend/app/routers/announcements.py. Office holidays send their own notice (Office holidays page).
definePageMeta({ roles: ['staff', 'admin'] })

type Category = 'general' | 'maintenance' | 'emergency' | 'holiday' | 'facilities' | 'meeting' | 'security'
interface Announcement {
  id: number, title: string, body: string, category: Category, send_at: string | null, sent_at: string | null
  created_at: string, sent_count: number, failed_count: number, by: string | null
}
const CATEGORIES: Record<Category, { label: string, icon: string, example: string }> = {
  general: { label: 'General', icon: '📢', example: 'Management office updates' },
  maintenance: { label: 'Maintenance', icon: '🛠️', example: 'Lift servicing' },
  emergency: { label: 'Emergency', icon: '🚨', example: 'Water supply disruption' },
  holiday: { label: 'Holiday', icon: '🏢', example: 'Office closure' },
  facilities: { label: 'Facilities', icon: '🏊', example: 'Swimming pool maintenance' },
  meeting: { label: 'Meeting', icon: '🗓️', example: 'Annual General Meeting' },
  security: { label: 'Security', icon: '🛡️', example: 'Visitor access changes' },
}

const api = useApi()
const { state } = useProperty()
const items = ref<Announcement[]>([])
const reach = ref(0)
const error = ref('')
const message = ref('')
const busy = ref(false)
const later = ref(false)
const category = ref<Category | ''>('')
const form = reactive({ title: '', body: '', category: 'general' as Category, send_at: '' })
const when = (iso: string) => new Date(iso).toLocaleString('en-MY', { dateStyle: 'medium', timeStyle: 'short' })
const preview = computed(() => `${CATEGORIES[form.category].icon} ${state.value.current?.name ?? ''}: ${form.title || 'Title'}\n\n${form.body || 'Your message'}`)
const shown = computed(() => items.value.filter(a => !category.value || a.category === category.value))
const minLocal = computed(() => {
  const d = new Date(Date.now() + 5 * 60000)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
})

async function load() {
  try {
    const data = await api<{ items: Announcement[], residents_on_telegram: number }>('/announcements')
    items.value = data.items
    reach.value = data.residents_on_telegram
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the announcements.')
  }
}
onMounted(load)

async function send() {
  const sendAt = later.value && form.send_at ? new Date(form.send_at) : null
  const question = sendAt
    ? `Schedule "${form.title}" for ${when(sendAt.toISOString())}? It goes to the residents linked to the bot then.`
    : `Send "${form.title}" to ${reach.value} resident(s) on Telegram now?`
  if (!window.confirm(question)) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api<{ sending_to: number, scheduled: boolean }>('/announcements', {
      method: 'POST', body: { title: form.title, body: form.body, category: form.category, send_at: sendAt?.toISOString() ?? null },
    })
    message.value = result.scheduled
      ? `Scheduled. It will be sent at ${when(sendAt!.toISOString())}.`
      : `Sending to ${result.sending_to} resident(s). Refresh in a minute to see how many it was delivered to.`
    Object.assign(form, { title: '', body: '', category: 'general', send_at: '' })
    later.value = false
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not send the announcement.')
  } finally {
    busy.value = false
  }
}
async function cancel(a: Announcement) {
  if (!window.confirm(`Cancel the scheduled announcement "${a.title}"? It will not be sent.`)) return
  try {
    await api(`/announcements/${a.id}/cancel`, { method: 'POST' })
    message.value = `"${a.title}" cancelled.`
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not cancel the announcement.')
  }
}
</script>

<template>
  <section class="announcements">
    <div class="page-head">
      <div>
        <h1>Announcements</h1>
        <p class="hint">Sent on Telegram to every resident of this property who is linked to the bot ({{ reach }} now). Residents can read the latest with <code>/announcements</code>.</p>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <div class="compose">
      <form class="card form" @submit.prevent="send">
        <h2>New announcement</h2>
        <label>Category
          <select v-model="form.category">
            <option v-for="(c, key) in CATEGORIES" :key="key" :value="key">{{ c.icon }} {{ c.label }} – {{ c.example }}</option>
          </select>
        </label>
        <label>Title <input v-model="form.title" required minlength="3" maxlength="120" :placeholder="'e.g. ' + CATEGORIES[form.category].example"></label>
        <label>Message <textarea v-model="form.body" required minlength="3" maxlength="2000" rows="5" placeholder="What, when, and what residents should do" /></label>
        <label class="check"><input v-model="later" type="checkbox"> Send later</label>
        <label v-if="later">Send at <input v-model="form.send_at" type="datetime-local" :min="minLocal" required></label>
        <button type="submit" :disabled="busy || (!reach && !later)">{{ later ? 'Schedule announcement' : 'Send to residents' }}</button>
      </form>
      <div class="card preview" aria-label="Preview of the Telegram message">
        <h2>Preview</h2>
        <p class="hint">What residents see on Telegram.</p>
        <div class="bubble">{{ preview }}</div>
      </div>
    </div>

    <div class="paper">
      <div class="paper-head">
        <h2>History ({{ shown.length }})</h2>
        <label class="filter">Category
          <select v-model="category">
            <option value="">All</option>
            <option v-for="(c, key) in CATEGORIES" :key="key" :value="key">{{ c.label }}</option>
          </select>
        </label>
      </div>
      <p v-if="!shown.length" class="hint empty">Nothing sent yet.</p>
      <table v-else>
        <thead><tr><th>When</th><th>Announcement</th><th>By</th><th>Delivered</th><th /></tr></thead>
        <tbody>
          <tr v-for="a in shown" :key="a.id">
            <td data-label="When">
              <span v-if="a.sent_at">{{ when(a.sent_at) }}</span>
              <span v-else><span class="chip scheduled">Scheduled</span><br>{{ a.send_at ? when(a.send_at) : '' }}</span>
            </td>
            <td data-label="Announcement"><span class="chip">{{ CATEGORIES[a.category]?.icon }} {{ CATEGORIES[a.category]?.label ?? a.category }}</span><br>
              <strong>{{ a.title }}</strong><br><span class="body">{{ a.body }}</span></td>
            <td data-label="By">{{ a.by ?? '–' }}</td>
            <td data-label="Delivered">
              <template v-if="a.sent_at">{{ a.sent_count }} resident{{ a.sent_count === 1 ? '' : 's' }}<span v-if="a.failed_count" class="late"> ({{ a.failed_count }} failed)</span></template>
              <span v-else class="hint">Not sent yet</span>
            </td>
            <td><button v-if="!a.sent_at" type="button" class="secondary" @click="cancel(a)">Cancel</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.announcements { display: grid; gap: var(--gap); }
.compose { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(260px, 1fr); gap: var(--gap); align-items: start; }
.form { display: grid; gap: 12px; }
.form label { display: grid; gap: 4px; }
.form .check { display: flex; align-items: center; gap: 8px; font-weight: 500; }
.preview { display: grid; gap: 8px; }
.bubble {
  margin-top: 6px; padding: 12px 14px; border-radius: 14px 14px 14px 4px; background: #eef6ff; border: 1px solid #d6e6f7;
  white-space: pre-wrap; overflow-wrap: anywhere; font-size: 15px; max-height: 360px; overflow: auto;
}
.paper-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.filter { display: flex; align-items: center; gap: 8px; }
.body { white-space: pre-line; }
.late { color: var(--red); }
.chip { background: var(--soft); }
.chip.scheduled { background: var(--tint); color: #7a4b00; }
@container workspace (max-width: 820px) { .compose { grid-template-columns: minmax(0, 1fr); } }
</style>
