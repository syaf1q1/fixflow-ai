<script setup lang="ts">
import '~/assets/main.css'

const { user, logout } = useAuth()
const route = useRoute()
const isJmb = computed(() => ['staff', 'admin'].includes(user.value?.role ?? ''))
// FR-44: the property switcher (only when this login may open more than one property)
const property = useProperty()
const ticketSummary = useState<Summary | null>('ticketSummary', () => null)
watch(() => user.value?.id, (id) => {
  // Keep the previous account's property out of the next session while it loads.
  property.state.value = { current: null, properties: [] }
  ticketSummary.value = null
  if (id && isJmb.value) property.load()
}, { flush: 'sync' })
// The manager's initial selection is resolved before navigation by auth.global.
if (isJmb.value) property.load()
const authPage = computed(() => !!route.meta.public)
// The reset link reuses /verify-email, so name the tab after what the page shows.
const pageTitle = computed(() => route.path === '/verify-email' && route.query.reset === '1'
  ? 'Choose a new password' : titles[route.path] ?? 'Ticket details')
const titles: Record<string, string> = {
  '/': 'Tickets', '/jobs': 'My jobs', '/renovations': 'Renovations', '/users': 'Accounts',
  '/audit': 'Audit log', '/stats': 'Stats', '/units': 'Unit history', '/residents': 'Residents', '/announcements': 'Announcements', '/resident-verify': 'Confirm your details', '/maintenance': 'Maintenance', '/fees': 'Maintenance fees', '/bookings': 'Facility bookings', '/water': 'Water bills', '/properties': 'Properties', '/portfolio': 'HQ Dashboard', '/holidays': 'Holidays', '/notifications': 'Notifications', '/contractors': 'Contractors', '/login': 'Log in', '/verify-email': 'Verify email', '/forgot-password': 'Forgot password',
}
useHead(() => ({ title: pageTitle.value + ' · HuniOne' }))

const drawer = ref(false)
watch(() => route.fullPath, () => { drawer.value = false })
</script>

<template>
  <WorkspaceNav v-if="user && !authPage" v-model:drawer="drawer" :user="user" @logout="logout" />
  <main :class="{ 'auth-page': authPage, 'dashboard': user && !authPage }" :inert="drawer && !authPage">
    <div :class="authPage ? 'auth-panel' : 'workspace'">
      <AuthScene v-if="authPage" />
      <NuxtPage />
    </div>
  </main>
</template>
