<script setup lang="ts">
import '~/assets/main.css'

const { user, logout } = useAuth()
const route = useRoute()
const isStaff = computed(() => user.value?.role === 'staff' || user.value?.role === 'admin')
const profile = ref<HTMLDetailsElement>()
const officeMenu = ref<HTMLDetailsElement>() // Units, Maintenance and Fees (Day 8) share one menu
// Name shown in the top bar. A demo inbox address "yourname+admin@gmail.com" shows "admin" (the part after +),
// so each test account keeps its own name and letter; "staff@fixflow.test" shows "staff".
const account = computed(() => {
  const name = user.value?.email.split('@')[0] ?? ''
  return name.includes('+') ? name.slice(name.lastIndexOf('+') + 1) || name : name
})
const roles = { staff: 'JMB staff', admin: 'JMB admin', contractor: 'Contractor' }
const authPage = computed(() => !!route.meta.public)
// The reset link reuses /verify-email, so name the tab after what the page shows.
const pageTitle = computed(() => route.path === '/verify-email' && route.query.reset === '1'
  ? 'Choose a new password' : titles[route.path] ?? 'Ticket details')
const titles: Record<string, string> = {
  '/': 'Tickets', '/jobs': 'My jobs', '/renovations': 'Renovations', '/users': 'Accounts',
  '/audit': 'Audit log', '/stats': 'Stats', '/units': 'Unit history', '/maintenance': 'Maintenance', '/fees': 'Maintenance fees', '/bookings': 'Facility bookings', '/water': 'Water bills', '/login': 'Log in', '/verify-email': 'Verify email', '/forgot-password': 'Forgot password',
}
useHead(() => ({ title: pageTitle.value + ' · FixFlow AI' }))

function hideProfile(event?: Event) {
  if (profile.value && (!event || !profile.value.contains(event.target as Node))) profile.value.open = false
}
onMounted(() => document.addEventListener('click', hideProfile))
onBeforeUnmount(() => document.removeEventListener('click', hideProfile))
watch(() => route.fullPath, () => {
  hideProfile()
  if (officeMenu.value) officeMenu.value.open = false
})
</script>

<template>
  <header v-if="user && !authPage" class="topbar">
    <div class="wrap bar">
      <NuxtLink :to="homeFor(user.role)" aria-label="FixFlow home"><FlowBrand /></NuxtLink>
      <nav aria-label="Main navigation">
        <template v-if="isStaff">
          <NuxtLink to="/" :class="{ current: route.path.startsWith('/complaints/') }"><FlowIcon name="tag" />Tickets</NuxtLink>
          <NuxtLink to="/renovations"><FlowIcon name="helmet" />Renovations</NuxtLink>
          <NuxtLink to="/stats"><FlowIcon name="layers" />Stats</NuxtLink>
          <details ref="officeMenu" class="office-menu" :class="{ current: ['/units', '/maintenance', '/fees', '/bookings', '/water'].includes(route.path) }">
            <summary><FlowIcon name="building" />Office<FlowIcon name="down" /></summary>
            <div class="account-menu card office-links">
              <NuxtLink to="/units"><FlowIcon name="building" />Unit history</NuxtLink>
              <NuxtLink to="/maintenance"><FlowIcon name="calendar" />Scheduled maintenance</NuxtLink>
              <NuxtLink to="/fees"><FlowIcon name="clipboard" />Maintenance fees</NuxtLink>
              <NuxtLink to="/bookings"><FlowIcon name="calendar" />Facility bookings</NuxtLink>
              <NuxtLink to="/water"><FlowIcon name="plumbing" />Water bills</NuxtLink>
            </div>
          </details>
        </template>
        <NuxtLink v-if="user.role === 'contractor'" to="/jobs"><FlowIcon name="briefcase" />My jobs</NuxtLink>
        <template v-if="user.role === 'admin'">
          <NuxtLink to="/users"><FlowIcon name="account" />Accounts</NuxtLink>
          <NuxtLink to="/audit"><FlowIcon name="security" />Audit log</NuxtLink>
        </template>
      </nav>
      <div class="tools">
        <StaffAlerts v-if="isStaff" />
        <details ref="profile" @keydown.esc="hideProfile()">
          <summary aria-label="Account menu">
            <span class="avatar">{{ account.charAt(0).toUpperCase() }}</span>
            <span class="identity"><strong>{{ account }}</strong></span>
            <FlowIcon name="down" />
          </summary>
          <div class="account-menu card">
            <strong>{{ user.email }}</strong>
            <p class="hint">{{ roles[user.role] }} · Residensi</p>
            <button type="button" class="secondary" @click="logout"><FlowIcon name="logout" />Log out</button>
          </div>
        </details>
      </div>
    </div>
  </header>
  <PropertyBanner v-if="!authPage && user && !route.path.startsWith('/complaints/')" />
  <main :class="{ 'auth-page': authPage }">
    <div :class="authPage ? 'auth-panel' : 'wrap workspace'">
      <PropertyBanner v-if="authPage" welcome />
      <NuxtPage />
    </div>
  </main>
</template>
