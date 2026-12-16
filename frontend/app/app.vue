<script setup lang="ts">
import '~/assets/main.css'

const { user, logout } = useAuth()
const route = useRoute()
const isStaff = computed(() => user.value?.role === 'staff' || user.value?.role === 'admin')
const profile = ref<HTMLDetailsElement>()
const account = computed(() => user.value?.email.split('@')[0] ?? '')
const roles = { staff: 'JMB staff', admin: 'JMB admin', contractor: 'Contractor' }
const authPage = computed(() => !!route.meta.public)
// The reset link reuses /verify-email, so name the tab after what the page shows.
const pageTitle = computed(() => route.path === '/verify-email' && route.query.reset === '1'
  ? 'Choose a new password' : titles[route.path] ?? 'Ticket details')
const titles: Record<string, string> = {
  '/': 'Tickets', '/jobs': 'My jobs', '/renovations': 'Renovations', '/users': 'Accounts',
  '/audit': 'Audit log', '/login': 'Log in', '/verify-email': 'Verify email', '/forgot-password': 'Forgot password',
}
useHead(() => ({ title: pageTitle.value + ' · FixFlow AI' }))

function hideProfile(event?: Event) {
  if (profile.value && (!event || !profile.value.contains(event.target as Node))) profile.value.open = false
}
onMounted(() => document.addEventListener('click', hideProfile))
onBeforeUnmount(() => document.removeEventListener('click', hideProfile))
watch(() => route.fullPath, () => hideProfile())
</script>

<template>
  <header v-if="user && !authPage" class="topbar">
    <div class="wrap bar">
      <NuxtLink :to="homeFor(user.role)" aria-label="FixFlow home"><FlowBrand /></NuxtLink>
      <nav aria-label="Main navigation">
        <template v-if="isStaff">
          <NuxtLink to="/" :class="{ current: route.path.startsWith('/complaints/') }"><FlowIcon name="tag" />Tickets</NuxtLink>
          <NuxtLink to="/renovations"><FlowIcon name="helmet" />Renovations</NuxtLink>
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
            <span class="avatar">{{ account.slice(0, 2).toUpperCase() }}</span>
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
