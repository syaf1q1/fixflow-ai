<script setup lang="ts">
// FR-57: the notification centre. HQ sees every branch (emergencies, escalations, office holidays and reopenings,
// announcements to residents); JMB admins and staff see their own property. Urgent ones (emergency, escalated) can be
// shown on their own. Each login keeps its own read/unread state.
import { CATEGORY, type Notice, type NoticeCategory, relative } from '~/utils/notices'

definePageMeta({ roles: ['staff', 'admin'] })

const api = useApi()
const property = useProperty()
const { user } = useAuth()
const unread = useState('notificationsUnread', () => ({ unread: 0, urgent_unread: 0 }))
const items = ref<Notice[]>([])
const more = ref(false)
const page = ref(1)
const error = ref('')
const loading = ref(false)
const filters = reactive({ property_id: '' as number | '', category: '' as NoticeCategory | '', view: 'all' as 'all' | 'unread' | 'urgent' })
const properties = computed(() => property.state.value.properties)
const hq = computed(() => user.value?.role === 'manager' && !property.state.value.current)
// Inside one property, only that property's; on the HQ overview, the chosen filter (or every property).
const scope = computed(() => hq.value ? filters.property_id || undefined : property.state.value.current?.id)

async function load(reset = true) {
  loading.value = true
  if (reset) page.value = 1
  try {
    const data = await api<{ items: Notice[], more: boolean, unread: number, urgent_unread: number }>('/notifications', {
      query: {
        page: page.value, page_size: 30, property_id: scope.value,
        category: filters.category || undefined, unread: filters.view === 'unread', urgent: filters.view === 'urgent',
      },
    })
    items.value = reset ? data.items : [...items.value, ...data.items]
    more.value = data.more
    unread.value = { unread: data.unread, urgent_unread: data.urgent_unread }
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load notifications.')
  } finally {
    loading.value = false
  }
}
onMounted(() => load())
watch(filters, () => load())

async function markRead(n: Notice) {
  if (n.read) return
  await api(`/notifications/${n.id}/read`, { method: 'POST' })
  n.read = true
  unread.value = await api('/notifications/count')
}
async function openNotice(n: Notice) {
  await markRead(n).catch(() => {})
  if (!n.link) return
  // A ticket belongs to one property: HQ enters that property first.
  if (hq.value && n.link.startsWith('/complaints/') && n.property_id) await property.select(n.property_id, n.link as '/')
  else await navigateTo(n.link)
}
async function readAll() {
  await api('/notifications/read-all', { method: 'POST', query: { property_id: scope.value } })
  await load()
}
const when = (iso: string) => new Date(iso).toLocaleString('en-MY', { dateStyle: 'medium', timeStyle: 'short' })
</script>

<template>
  <section class="notifications">
    <div class="page-head">
      <div>
        <p class="eyebrow">{{ hq ? 'HQ Management · All properties' : property.state.value.current?.name }}</p>
        <h1>Notifications</h1>
        <p class="hint">{{ unread.unread }} unread<template v-if="unread.urgent_unread"> · <span class="urgent-text">{{ unread.urgent_unread }} urgent</span></template></p>
      </div>
      <button type="button" class="secondary" :disabled="!unread.unread" @click="readAll"><FlowIcon name="check" />Mark all as read</button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <div class="filters card">
      <div role="group" aria-label="Show" class="views">
        <button type="button" :aria-pressed="filters.view === 'all'" @click="filters.view = 'all'">All</button>
        <button type="button" :aria-pressed="filters.view === 'unread'" @click="filters.view = 'unread'">Unread</button>
        <button type="button" :aria-pressed="filters.view === 'urgent'" @click="filters.view = 'urgent'">Urgent alerts</button>
      </div>
      <label v-if="hq && properties.length > 1">Property
        <select v-model="filters.property_id">
          <option value="">All properties</option>
          <option v-for="p in properties" :key="p.id" :value="p.id">{{ p.name }}</option>
        </select>
      </label>
      <label>Category
        <select v-model="filters.category">
          <option value="">All categories</option>
          <option v-for="(c, key) in CATEGORY" :key="key" :value="key">{{ c.label }}</option>
        </select>
      </label>
    </div>

    <div class="paper">
      <p v-if="loading && !items.length" class="hint empty" role="status">Loading…</p>
      <p v-else-if="!items.length" class="hint empty">No notifications{{ filters.view !== 'all' || filters.category || filters.property_id ? ' match these filters' : ' yet' }}.</p>
      <ul v-else class="list">
        <li v-for="n in items" :key="n.id" :class="{ unread: !n.read, urgent: n.urgent }">
          <i :style="{ background: CATEGORY[n.category].colour }" />
          <div class="text">
            <button type="button" class="title" @click="openNotice(n)">{{ n.title }}</button>
            <p v-if="n.body" class="body">{{ n.body }}</p>
            <p class="meta"><span class="chip" :style="{ '--c': CATEGORY[n.category].colour }">{{ CATEGORY[n.category].label }}</span>
              <span :title="when(n.created_at)">{{ relative(n.created_at) }}</span></p>
          </div>
          <button v-if="!n.read" type="button" class="secondary small" @click="markRead(n)">Mark as read</button>
        </li>
      </ul>
      <div v-if="more" class="pager"><button type="button" class="secondary" :disabled="loading" @click="page++; load(false)">Show older</button></div>
    </div>
  </section>
</template>

<style scoped>
.notifications { display: grid; gap: var(--gap); }
.urgent-text { color: var(--red); font-weight: 500; }
.filters { display: flex; flex-wrap: wrap; gap: 14px; align-items: end; padding: 14px 18px; }
.filters label { display: grid; gap: 4px; }
.views { display: flex; gap: 4px; flex-wrap: wrap; }
.views button { background: transparent; color: var(--muted); min-height: 38px; padding: 6px 14px; font-weight: 500; }
.views button[aria-pressed=true], .views button:hover { background: var(--tint); color: var(--accent); }
.list { list-style: none; margin: 0; padding: 0; }
.list li { display: flex; gap: 14px; align-items: flex-start; padding: 16px 18px; border-top: 1px solid var(--line); }
.list li:first-child { border-top: 0; }
.list li strong { font-weight: 500; }
.list li.unread { background: #fffaf0; }
.list li.unread strong { font-weight: 600; }
.list li.urgent.unread { box-shadow: inset 4px 0 0 #d92d3a; }
.list i { flex: none; width: 12px; height: 12px; border-radius: 50%; margin-top: 7px; }
.text { flex: 1; min-width: 0; }
.title { background: none; color: var(--ink); padding: 0; min-height: 0; font-size: 16px; font-weight: 500; text-align: left; }
.unread .title { font-weight: 750; }
.title:hover { text-decoration: underline; background: none; }
.body { color: var(--muted); margin-top: 3px; white-space: pre-line; }
.meta { display: flex; gap: 10px; align-items: center; margin-top: 6px; color: var(--muted); font-size: 14px; }
.meta .chip { background: color-mix(in srgb, var(--c) 14%, white); color: color-mix(in srgb, var(--c) 70%, black); }
.small { min-height: 34px; padding: 5px 12px; font-size: 14px; flex: none; }
</style>
