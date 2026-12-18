<script setup lang="ts">
// All property teams and contractors share this login. The server resolves the account's access.
definePageMeta({ public: true })

const { user, login } = useAuth()
const route = useRoute()
const email = ref('')
const password = ref('')
const showPassword = ref(false)
const error = ref('')
const busy = ref(false)

// Only go back to a page on this site ("/..."), never to another website (open redirect).
function nextPage(fallback: string): string {
  const next = route.query.next
  return typeof next === 'string' && next.startsWith('/') && !next.startsWith('//') ? next : fallback
}

async function submit() {
  error.value = ''
  showPassword.value = false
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
    <span class="login-mark"><FlowIcon name="login" /></span>
    <h1>Welcome back</h1>
    <p class="hint">Log in to your HuniOne account.</p>
    <form class="form" @submit.prevent="submit">
      <label>Email address
        <span class="input-icon">
          <FlowIcon name="mail" />
          <input v-model="email" type="email" required maxlength="255" autocomplete="username" placeholder="you@example.com">
        </span>
      </label>
      <div class="password-field">
        <div class="password-label">
          <label for="login-password">Password</label>
          <NuxtLink to="/forgot-password">Forgot password?</NuxtLink>
        </div>
        <div class="input-icon">
          <FlowIcon name="lock" />
          <input id="login-password" v-model="password" :type="showPassword ? 'text' : 'password'"
                 required maxlength="64" autocomplete="current-password" placeholder="Enter your password">
          <button type="button" class="icon-button" :aria-label="showPassword ? 'Hide password' : 'Show password'"
                  aria-controls="login-password" @click="showPassword = !showPassword">
            <FlowIcon :name="showPassword ? 'eyeOff' : 'eye'" />
          </button>
        </div>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">{{ busy ? 'Logging in…' : 'Log in' }}<FlowIcon name="forward" /></button>
    </form>
  </section>
</template>

<style scoped>
.login-mark {
  display: inline-grid; place-items: center; width: 50px; height: 50px; margin-bottom: 12px;
  border-radius: 16px; color: var(--accent); background: var(--tint); border: 1px solid #f3dca2;
}
.login-mark .icon { width: 26px; height: 26px; }
.password-field { display: grid; gap: 7px; }
.password-label { display: flex; justify-content: space-between; align-items: baseline; gap: 4px 12px; flex-wrap: wrap; }
.password-label a { font-size: 14px; }
.password-field input { padding-right: 48px; }
.password-field input::-ms-reveal { display: none; }
.password-field button { position: absolute; top: 50%; transform: translateY(-50%); right: 4px; background: transparent; }
.password-field .icon { width: 19px; height: 19px; }
@media (max-width: 800px) {
  .login-mark { display: none; }
}
</style>
