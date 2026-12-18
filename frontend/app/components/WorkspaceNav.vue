<script setup lang="ts">
import type { SessionUser } from '~/composables/useAuth'

const props = defineProps<{ user: SessionUser }>()
defineEmits<{ logout: [] }>()
const drawer = defineModel<boolean>('drawer', { required: true })
const route = useRoute()
const { state } = useProperty()
// FR-55: the management company sees its own menu until it opens a property, then that property's menu
const overview = computed(() => props.user.role === 'manager'
  && (isManagementPage(route.path) || (isSharedPage(route.path) && !state.value.current)))
const inProperty = computed(() => props.user.role === 'manager' && !overview.value && !!state.value.current)
const activeSection = computed(() => route.path === '/portfolio' ? route.path + route.hash : '')
const roles = { staff: 'JMB staff', admin: 'JMB admin', contractor: 'Contractor', manager: 'HQ Management' }
const account = computed(() => {
  const name = props.user.email.split('@')[0] ?? ''
  return name.slice(name.lastIndexOf('+') + 1) || name
})
const groups = computed(() => {
  if (props.user.role === 'contractor') return [
    { title: 'Assignments', short: 'Jobs', icon: 'briefcase', links: [{ to: '/jobs', icon: 'briefcase', name: 'My jobs' }] },
  ]
  if (overview.value) return [
    { title: 'HQ Management', short: 'HQ', icon: 'overview', links: [
      { to: '/portfolio', icon: 'overview', name: 'HQ Dashboard' },
      { to: '/portfolio#map', icon: 'pin', name: 'Property map' },
      { to: '/holidays', icon: 'door', name: 'Holiday calendar' },
      { to: '/notifications', icon: 'bell', name: 'Notifications' },
    ] },
    { title: 'Administration', short: 'Admin', icon: 'security', links: [
      { to: '/properties', icon: 'building', name: 'Properties' },
      { to: '/contractors', icon: 'briefcase', name: 'Contractors' },
      { to: '/users', icon: 'account', name: 'Accounts' },
      { to: '/audit', icon: 'security', name: 'Audit log' },
    ] },
  ]
  return [
    { title: 'Workspace', short: 'Work', icon: 'ticket', links: [
      { to: '/', icon: 'ticket', name: 'Tickets' },
      { to: '/renovations', icon: 'helmet', name: 'Renovations' },
      { to: '/maintenance', icon: 'wrench', name: 'Maintenance' },
      { to: '/stats', icon: 'charts', name: 'Stats' },
    ] },
    { title: 'Residents', short: 'Residents', icon: 'users', links: [
      { to: '/residents', icon: 'users', name: 'Residents' },
      { to: '/units', icon: 'history', name: 'Unit history' },
      { to: '/announcements', icon: 'announce', name: 'Announcements' },
    ] },
    { title: 'Property office', short: 'Office', icon: 'building', links: [
      { to: '/bookings', icon: 'calendar', name: 'Facility bookings' },
      { to: '/fees', icon: 'wallet', name: 'Maintenance fees' },
      { to: '/water', icon: 'plumbing', name: 'Water bills' },
      { to: '/holidays', icon: 'door', name: 'Office holidays' },
    ] },
    ...(props.user.role === 'admin' ? [{ title: 'Management', short: 'Admin', icon: 'security', links: [
      { to: '/users', icon: 'account', name: 'Accounts' },
      { to: '/audit', icon: 'security', name: 'Audit log' },
      { to: '/notifications', icon: 'bell', name: 'Notifications' },
    ] }] : []),
  ]
})

// The page you are on: the HQ dashboard's map (#map) counts as a page of its own; a ticket is part of Tickets.
const here = computed(() => route.path === '/portfolio' ? route.path + route.hash
  : route.path.startsWith('/complaints/') ? '/' : route.path)
const isCurrent = (to: string) => to === here.value
// The rail picks a group; the pills across the top are that group's pages.
const activeGroup = computed(() => groups.value.find(g => g.links.some(l => l.to === here.value || l.to === route.path))
  ?? groups.value[0])

const menu = ref<HTMLButtonElement>()
const close = ref<HTMLButtonElement>()
const profile = ref<HTMLDetailsElement>()
const finder = ref<HTMLDialogElement>()
const query = ref('')
const matches = computed(() => groups.value.flatMap(group => group.links)
  .filter(link => link.name.toLowerCase().includes(query.value.trim().toLowerCase())))
function openMatch() {
  const match = matches.value[0]
  if (!match) return
  finder.value?.close()
  navigateTo(match.to)
}
function openSearch() {
  query.value = ''
  finder.value?.showModal()
}
function hideProfile(event?: Event) {
  if (profile.value && (!event || !profile.value.contains(event.target as Node))) profile.value.open = false
}
function closeDrawer() {
  drawer.value = false
  nextTick(() => menu.value?.focus())
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (profile.value?.open) hideProfile()
    else if (drawer.value) closeDrawer()
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && finder.value
      && !drawer.value && !document.querySelector('dialog[open]')) {
    event.preventDefault()
    openSearch()
  }
}
const today = ref(new Date())
const dateFormat = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kuala_Lumpur' })
function onResize() {
  if (drawer.value) drawer.value = false
}
const compact = window.matchMedia('(max-width: 960px)')
let clock: ReturnType<typeof setInterval>
onMounted(() => {
  clock = setInterval(() => { today.value = new Date() }, 60000)
  compact.addEventListener('change', onResize)
  document.addEventListener('click', hideProfile)
  document.addEventListener('keydown', keydown)
})
onBeforeUnmount(() => {
  clearInterval(clock)
  compact.removeEventListener('change', onResize)
  document.removeEventListener('click', hideProfile)
  document.removeEventListener('keydown', keydown)
})
watch(drawer, async open => {
  if (open) {
    await nextTick()
    close.value?.focus()
  }
})
watch(() => route.fullPath, () => {
  hideProfile()
  finder.value?.close()
})
</script>

<template>
  <div v-if="drawer" class="scrim" @click="closeDrawer" />
  <!-- Desktop: a slim icon rail of groups. Phone: the same aside opens as a full drawer with every page. -->
  <aside id="sidebar" class="rail" :class="{ visible: drawer }" aria-label="Workspace">
    <div class="mast">
      <NuxtLink :to="homeFor(user.role)" class="logo" aria-label="HuniOne home" @click="drawer = false"><FlowBrand /></NuxtLink>
      <button ref="close" class="icon-button mobile" aria-label="Close navigation" @click="closeDrawer"><FlowIcon name="x" /></button>
    </div>
    <nav class="groups" aria-label="Sections">
      <NuxtLink v-for="group in groups" :key="group.title" :to="group.links[0]!.to" class="group"
                :class="{ on: group === activeGroup }" :title="group.title"
                :aria-current-value="group === activeGroup ? 'location' : 'false'">
        <span class="disc"><FlowIcon :name="group.icon" /></span><small>{{ group.short }}</small>
      </NuxtLink>
    </nav>
    <nav class="drawer-list" aria-label="Main navigation">
      <NuxtLink v-if="inProperty" to="/portfolio#map" class="button back"><FlowIcon name="left" />Back to HQ</NuxtLink>
      <div v-for="group in groups" :key="group.title">
        <p>{{ group.title }}</p>
        <NuxtLink v-for="link in group.links" :key="link.to" :to="link.to" :class="{ current: isCurrent(link.to) }"
                  :aria-current-value="isCurrent(link.to) ? 'page' : 'false'" @click="drawer = false">
          <FlowIcon :name="link.icon" />{{ link.name }}
        </NuxtLink>
      </div>
    </nav>
  </aside>
  <header class="topbar" :inert="drawer">
    <button ref="menu" class="icon-button mobile" aria-label="Open navigation" aria-controls="sidebar"
            :aria-expanded="drawer" @click="drawer = true"><FlowIcon name="menu" /></button>
    <div class="where">
      <PropertyBanner v-if="!overview && state.current && user.role !== 'contractor'" :property="state.current" />
      <div v-else-if="overview" class="company"><strong>HQ Management</strong><small>All properties</small></div>
      <strong v-else>{{ user.role === 'contractor' ? 'Contractor portal' : 'HuniOne' }}</strong>
    </div>
    <nav class="pills" :aria-label="activeGroup?.title">
      <NuxtLink v-for="link in activeGroup?.links" :key="link.to" :to="link.to" class="pill"
                :class="{ current: isCurrent(link.to) }" :aria-current-value="isCurrent(link.to) ? 'page' : 'false'">
        <FlowIcon :name="link.icon" />{{ link.name }}
      </NuxtLink>
    </nav>
    <div class="tools">
      <template v-if="user.role !== 'contractor'">
        <button class="find" aria-label="Search pages" @click="openSearch">
          <FlowIcon name="search" /><span>Search</span><kbd>Ctrl K</kbd>
        </button>
        <dialog ref="finder" aria-label="Search pages">
          <form role="search" class="page-head" @submit.prevent="openMatch">
            <input v-model="query" type="search" aria-label="Find a page" autofocus placeholder="Search pages…">
            <button type="button" class="icon-button" aria-label="Close search" @click="finder?.close()"><FlowIcon name="x" /></button>
          </form>
          <NuxtLink v-for="item in matches" :key="item.to" :to="item.to" @click="finder?.close()"><FlowIcon :name="item.icon" />{{ item.name }}</NuxtLink>
          <p v-if="!matches.length" class="hint">No matching pages.</p>
        </dialog>
      </template>
      <template v-if="user.role !== 'contractor'">
        <SimulatorLink />
        <NotificationBell />
      </template>
      <template v-if="user.role !== 'contractor' && !overview">
        <StaffAlerts />
        <LogComplaint />
      </template>
      <details ref="profile" class="profile">
        <summary :aria-label="'Account menu, ' + account">
          <span class="avatar">{{ account.charAt(0).toUpperCase() }}</span>
        </summary>
        <div class="account-menu card">
          <strong class="who">{{ account }}</strong>
          <p class="hint">{{ user.email }}</p>
          <p class="hint">{{ roles[user.role] }}<template v-if="state.current"> · {{ state.current.name }}</template></p>
          <p class="hint date"><FlowIcon name="calendar" />{{ dateFormat.format(today) }}</p>
          <button type="button" class="secondary" @click="$emit('logout')"><FlowIcon name="logout" />Log out</button>
        </div>
      </details>
    </div>
  </header>
</template>

<style scoped>
/* Slim rail + pill tabs (Day 11 redesign). Everything floats on the page background; white is for cards and pills. */
.rail { position: fixed; top: 0; left: 0; bottom: 0; width: var(--rail); display: flex; flex-direction: column; align-items: center; z-index: 10; background: var(--wash); }
.mast { height: var(--bar); display: flex; align-items: center; justify-content: center; flex: none; }
.logo { display: grid; place-items: center; text-decoration: none; }
.logo :deep(.brand) { font-size: 0; gap: 0; }
.logo :deep(.brand svg) { width: 34px; height: 32px; }
.groups { flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 14px; padding-bottom: var(--bar); }
.group { display: grid; justify-items: center; gap: 5px; color: var(--muted); text-decoration: none; font-weight: 500; }
.group:hover { text-decoration: none; color: var(--accent); }
.disc {
  display: grid; place-items: center; width: 50px; height: 50px; border-radius: 50%; background: var(--panel);
  color: var(--ink); box-shadow: 0 2px 10px #21304413; transition: background-color .15s, color .15s, transform .15s;
}
.disc .icon { width: 21px; height: 21px; }
.group small { font-size: 13.5px; letter-spacing: .01em; }
.group:hover .disc { color: var(--accent); background: var(--tint); }
@media (prefers-reduced-motion: no-preference) {
  .group:hover .disc { transform: translateY(-1px); }
  .pill { transition: background-color .15s, color .15s; }
}
.group.on .disc { background: var(--accent); color: var(--gold); box-shadow: 0 6px 16px #242a3533; }
.group.on small { color: var(--accent); }
.group.back .disc { background: var(--tint); color: var(--accent); }
.drawer-list { display: none; }

.topbar {
  position: fixed; top: 0; left: var(--rail); right: 0; height: var(--bar); z-index: 8; background: var(--bg);
  display: flex; align-items: center; gap: 14px; padding: 0 var(--edge) 0 0;
}
.where { flex: 0 1 230px; min-width: 120px; }
.company { display: grid; line-height: 1.35; }
.company small { color: var(--muted); font-size: 13.5px; }
.pills { flex: 1; min-width: 0; display: flex; gap: 8px; overflow-x: auto; scrollbar-width: none; padding: 4px 2px; mask-image: linear-gradient(90deg, #000 92%, transparent); }
.pills::-webkit-scrollbar { display: none; }
.pill {
  flex: none; display: inline-flex; align-items: center; gap: 8px; height: 40px; padding: 0 16px; border-radius: 999px;
  background: var(--panel); color: var(--ink); font-size: 14.5px; font-weight: 500; white-space: nowrap; box-shadow: 0 1px 4px #2030450b;
}
.pill .icon { width: 16px; height: 16px; color: var(--muted); }
.pill:hover { text-decoration: none; color: var(--accent); background: var(--tint); }
.pill:hover .icon { color: var(--accent); }
.pill.current { background: var(--accent); color: white; box-shadow: 0 6px 16px #242a3526; }
.pill.current .icon { color: var(--gold); }
.tools { display: flex; align-items: center; gap: 10px; flex: none; }
.find {
  border-radius: 999px; background: var(--panel); border: 0; color: var(--muted); font-weight: 450; font-size: 14px;
  height: 40px; padding: 0 14px; width: clamp(150px, 13vw, 230px); justify-content: start; box-shadow: 0 1px 4px #2030450b;
}
.find .icon { width: 16px; }
.find kbd { margin-left: auto; font-family: inherit; font-size: 13px; border-radius: 5px; border: 1px solid var(--line); padding: 1px 5px; }
.find:hover:not(:disabled) { background: var(--panel); color: var(--accent); }
.tools :deep(.bell) { background: var(--panel); color: var(--ink); box-shadow: 0 1px 4px #2030450b; }
.tools :deep(.add) { border-radius: 999px; }
.tools :deep(.add .icon) { color: var(--gold); }
.profile { position: relative; }
.profile summary { list-style: none; border-radius: 50%; }
.profile summary::-webkit-details-marker { display: none; }
.avatar { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 50%; font-weight: 700; background: var(--tint); color: var(--ink); border: 2px solid white; box-shadow: 0 1px 4px #1725391a; }
.profile[open] .avatar { outline: 2px solid var(--accent); }
.account-menu { position: absolute; right: 0; top: calc(100% + 8px); width: min(290px, 92vw); padding: 16px; box-shadow: 0 10px 34px #1c253829; display: grid; gap: 4px; z-index: 12; }
.who { text-transform: capitalize; }
.account-menu .date { display: flex; align-items: center; gap: 6px; }
.account-menu .date .icon { width: 14px; }
.account-menu button { width: 100%; margin-top: 8px; }
dialog a { display: flex; align-items: center; gap: 11px; font-size: 14px; padding: 0 12px; color: #353e49; font-weight: 500; min-height: 40px; border-radius: 8px; }
dialog a:hover { background: var(--soft); color: var(--accent); text-decoration: none; }
dialog input { flex: 1; }
.mobile { display: none; }
@media (max-width: 1500px) { .tools :deep(.add span) { display: none; } .tools :deep(.add) { width: 40px; padding: 0; } }
@media (max-width: 1280px) { .pill .icon { display: none; } .pills { gap: 6px; } .find span, .find kbd { display: none; } .find { width: 40px; padding: 0; justify-content: center; } .where { flex-basis: 180px; } }
@media (min-width: 961px) and (max-height: 700px) { .groups { gap: 8px; } .disc { width: 42px; height: 42px; } }

/* Phone and small tablet: no rail; the menu button opens a drawer listing every page */
@media (max-width: 960px) {
  .rail { display: none; width: min(300px, 90vw); align-items: stretch; background: var(--panel); border-right: 1px solid var(--line); }
  .rail.visible { display: flex; }
  .mast { justify-content: space-between; padding: 0 16px; }
  .logo :deep(.brand) { font-size: 22px; gap: 9px; }
  .groups { display: none; }
  .drawer-list { display: block; flex: 1; overflow-y: auto; padding: 0 12px 14px; }
  .drawer-list p { color: var(--muted); text-transform: uppercase; letter-spacing: .12em; font-weight: 500; font-size: 13px; margin: 15px 12px 6px; }
  .drawer-list a { display: flex; align-items: center; gap: 11px; min-height: 44px; padding: 0 12px; border-radius: 8px; color: #353e49; font-weight: 500; }
  .drawer-list a.current { background: var(--tint); color: var(--accent); font-weight: 500; }
  .drawer-list .back { margin-top: 8px; justify-content: flex-start; background: var(--tint); color: var(--accent); }
  .mobile { display: inline-flex; }
  .scrim { background: #1c263555; position: fixed; inset: 0; z-index: 9; }
  .topbar { padding-left: 8px; gap: 8px; }
  .pills { display: none; }
  .where { flex: 1; }
}
@media (max-width: 410px) { .find { display: none; } }
</style>
