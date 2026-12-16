<script setup lang="ts">
// Staff, contractor and admin login (FR-20). Lock after 5 wrong tries is done by the backend (NFR-02).
definePageMeta({ public: true })

const { user, login } = useAuth()
const route = useRoute()
const email = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

// Only go back to a page on this site ("/..."), never to another website (open redirect).
function nextPage(fallback: string): string {
  const next = route.query.next
  return typeof next === 'string' && next.startsWith('/') && !next.startsWith('//') ? next : fallback
}

async function submit() {
  error.value = ''
  busy.value = true
  try {
    const signedIn = await login(email.value, password.value)
    password.value = ''
    await navigateTo(nextPage(homeFor(signedIn.role)))
  } catch (e) {
    error.value = errorMessage(e, 'Could not log in. Is the backend running?')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (user.value) navigateTo(homeFor(user.value.role))
})
</script>

<template>
  <section class="auth-content">
    <p class="eyebrow">Management office</p>
    <h1>Welcome back</h1>
    <p class="hint">Log in with your staff or contractor account.</p>
    <form class="form" @submit.prevent="submit">
      <label>Email
        <span class="input-icon">
          <FlowIcon name="mail" />
          <input v-model="email" type="email" required maxlength="255" autocomplete="username" placeholder="you@example.com">
        </span>
      </label>
      <label>Password
        <span class="input-icon">
          <FlowIcon name="lock" />
          <input v-model="password" type="password" required maxlength="64" autocomplete="current-password" placeholder="Enter your password">
        </span>
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">{{ busy ? 'Logging in…' : 'Log in' }}<FlowIcon name="right" /></button>
    </form>
    <p class="auth-switch"><NuxtLink to="/forgot-password">Forgot password?</NuxtLink></p>
  </section>
</template>
