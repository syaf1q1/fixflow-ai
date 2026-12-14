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
  <section class="card login">
    <h1>FixFlow AI</h1>
    <p class="hint">Residensi Contoh management office – staff and contractor login</p>
    <form class="form" @submit.prevent="submit">
      <label>Email <input v-model="email" type="email" required maxlength="255" autocomplete="username"></label>
      <label>Password
        <input v-model="password" type="password" required maxlength="64" autocomplete="current-password">
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">{{ busy ? 'Logging in…' : 'Log in' }}</button>
    </form>
  </section>
</template>

<style scoped>
.login { max-width: 380px; margin: 60px auto; }
.login h1 { margin: 0 0 4px; }
</style>
