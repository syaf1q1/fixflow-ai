<script setup lang="ts">
// Forgot password (FR-31): emails a one-time link that opens /verify-email?reset=1.
// The answer is the same whether or not the email has an account, so this page cannot be used to find accounts.
definePageMeta({ public: true })

const api = useApi()
const email = ref('')
const message = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  message.value = ''
  error.value = ''
  busy.value = true
  try {
    const result = await api<{ detail: string }>('/auth/forgot-password', { method: 'POST', body: { email: email.value } })
    message.value = result.detail
  } catch (e) {
    error.value = errorMessage(e, 'Could not send the request. Is the backend running?')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="auth-content">
    <p class="eyebrow">Management office</p>
    <h1>Forgot your password?</h1>
    <p class="hint">Enter the email you log in with. We will send you a link to choose a new password.</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>
    <form v-else class="form" @submit.prevent="submit">
      <label>Email
        <span class="input-icon">
          <FlowIcon name="mail" />
          <input v-model="email" type="email" required maxlength="255" autocomplete="username" placeholder="you@example.com">
        </span>
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">{{ busy ? 'Sending…' : 'Send reset link' }}<FlowIcon name="right" /></button>
    </form>
    <p class="auth-switch"><NuxtLink to="/login">Back to login</NuxtLink></p>
  </section>
</template>
