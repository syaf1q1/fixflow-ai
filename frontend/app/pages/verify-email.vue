<script setup lang="ts">
// Opened from the "verify your email" link (FR-20): checks the one-time link and sets the first password.
definePageMeta({ public: true })

const route = useRoute()
const api = useApi()
const token = computed(() => (typeof route.query.token === 'string' ? route.query.token : ''))
const password = ref('')
const confirm = ref('')
const error = ref('')
const done = ref(false)
const busy = ref(false)

async function submit() {
  error.value = ''
  if (password.value.length < 12) {
    error.value = 'Use at least 12 characters.'
    return
  }
  if (password.value !== confirm.value) {
    error.value = 'The two passwords are different.'
    return
  }
  busy.value = true
  try {
    await api('/auth/verify-email', { method: 'POST', body: { token: token.value, password: password.value } })
    done.value = true
  } catch (e) {
    error.value = errorMessage(e, 'Could not verify. Try the link again or ask the admin for a new one.')
  } finally {
    busy.value = false
    password.value = ''
    confirm.value = ''
  }
}
</script>

<template>
  <section class="auth-content">
    <p class="eyebrow">Account setup</p>
    <h1>Verify your email</h1>
    <p v-if="!token" class="error" role="alert">This link is incomplete. Open the full link from the email.</p>
    <template v-else-if="done">
      <p class="ok" role="status">Your email is verified and your password is set.</p>
      <NuxtLink to="/login" class="button">Go to login</NuxtLink>
    </template>
    <form v-else class="form" @submit.prevent="submit">
      <p class="hint">Use 12 to 64 characters for your new password.</p>
      <label>New password
        <input v-model="password" type="password" required minlength="12" maxlength="64" autocomplete="new-password">
      </label>
      <label>Type it again
        <input v-model="confirm" type="password" required minlength="12" maxlength="64" autocomplete="new-password">
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">Verify and set password</button>
    </form>
  </section>
</template>
