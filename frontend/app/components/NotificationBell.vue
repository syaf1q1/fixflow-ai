<script setup lang="ts">
// FR-57: the notification centre's bell. The number is this login's unread notifications (HQ: every property; JMB
// admins and staff: their own). Red when an unread one is urgent (an emergency or an escalated ticket).
import { CATEGORY, type Notice, relative } from '~/utils/notices'

const api = useApi()
const panel = ref<HTMLDialogElement>()
const unread = useState('notificationsUnread', () => ({ unread: 0, urgent_unread: 0 }))
const items = ref<Notice[]>([])
const loading = ref(false)
const error = ref('')

async function refresh() {
  try {
    unread.value = await api('/notifications/count')
  } catch { /* the badge simply stays as it was */ }
}
async function openPanel() {
  panel.value?.showModal()
  loading.value = true
  error.value = ''
  try {
    const data = await api<{ items: Notice[], unread: number, urgent_unread: number }>('/notifications', { query: { page_size: 8 } })
    items.value = data.items
    unread.value = { unread: data.unread, urgent_unread: data.urgent_unread }
  } catch (e) {
    error.value = errorMessage(e, 'Could not load notifications.')
  } finally {
    loading.value = false
  }
}
async function openNotice(n: Notice) {
  if (!n.read) {
    await api(`/notifications/${n.id}/read`, { method: 'POST' }).catch(() => {})
    n.read = true
    await refresh()
  }
  panel.value?.close()
  if (n.link) await navigateTo(n.link)
}
async function readAll() {
  await api('/notifications/read-all', { method: 'POST' })
  items.value.forEach(n => { n.read = true })
  await refresh()
}
let timer: ReturnType<typeof setInterval>
onMounted(() => {
  refresh()
  timer = setInterval(() => { if (!document.hidden) refresh() }, 30000)
})
onBeforeUnmount(() => clearInterval(timer))
const label = computed(() => unread.value.unread > 99 ? '99+' : String(unread.value.unread))
</script>

<template>
  <button class="icon-button bell" :aria-label="`Notifications, ${unread.unread} unread`" title="Notifications" @click="openPanel">
    <FlowIcon name="bell" />
    <b v-if="unread.unread" :class="{ urgent: unread.urgent_unread }">{{ label }}</b>
  </button>
  <dialog ref="panel" class="notices" aria-labelledby="notices-title">
    <div class="page-head">
      <h2 id="notices-title">Notifications <span v-if="unread.unread" class="count">{{ unread.unread }} unread</span></h2>
      <button class="icon-button" aria-label="Close notifications" @click="panel?.close()"><FlowIcon name="x" /></button>
    </div>
    <p v-if="loading && !items.length" role="status" class="hint">Loading…</p>
    <p v-else-if="error" class="error" role="alert">{{ error }}</p>
    <p v-else-if="!items.length" class="hint">No notifications yet.</p>
    <ul v-else>
      <li v-for="n in items" :key="n.id">
        <button type="button" :class="{ unread: !n.read }" @click="openNotice(n)">
          <i :style="{ background: CATEGORY[n.category].colour }" />
          <span>
            <strong>{{ n.title }}</strong>
            <small>{{ CATEGORY[n.category].label }} · {{ relative(n.created_at) }}</small>
          </span>
        </button>
      </li>
    </ul>
    <div class="actions">
      <button type="button" class="secondary" :disabled="!unread.unread" @click="readAll">Mark all as read</button>
      <NuxtLink to="/notifications" class="button" @click="panel?.close()">View all notifications</NuxtLink>
    </div>
  </dialog>
</template>

<style scoped>
.bell { position: relative; }
.bell .icon { width: 22px; height: 22px; }
.bell b {
  position: absolute; top: -3px; right: -4px; min-width: 19px; height: 19px; padding: 0 5px; border-radius: 10px;
  display: grid; place-items: center; font-size: 12px; font-weight: 700; line-height: 1; color: white;
  border: 2px solid var(--bg); box-sizing: border-box; pointer-events: none;
  background: var(--accent);
}
.bell b.urgent { background: #d92d3a; }
.notices { width: min(460px, 94vw); }
.count { font-size: 14px; font-weight: 500; color: var(--muted); margin-left: 6px; }
ul { list-style: none; padding: 0; margin: 8px 0; display: grid; }
li + li { border-top: 1px solid var(--line); }
li button {
  width: 100%; display: flex; gap: 12px; align-items: flex-start; justify-content: flex-start; text-align: left;
  background: none; color: var(--ink); padding: 12px 6px; border-radius: 10px; font-weight: 500;
}
li button:hover { background: var(--soft); }
li button strong { font-weight: 500; }
li button.unread strong { font-weight: 600; }
li button:not(.unread) { color: var(--muted); }
i { flex: none; width: 10px; height: 10px; border-radius: 50%; margin-top: 7px; }
strong, small { display: block; }
small { color: var(--muted); font-size: 14px; margin-top: 2px; font-weight: 450; }
.actions { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; padding-top: 8px; }
</style>
