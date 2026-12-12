<script setup lang="ts">
// TODO (Day 1): POST /auth/login, keep the token in memory or a secure cookie (not localStorage),
//   then go to "/" (staff) or "/jobs" (contractor). Show the "account locked" message on 423.
const email = ref('')
const password = ref('')
</script>

<template>
  <form @submit.prevent>
    <h1>Staff login</h1>
    <label>Email <input v-model="email" type="email" required maxlength="255"></label>
    <label>Password <input v-model="password" type="password" required maxlength="64"></label>
    <button type="submit">Log in</button>
  </form>
</template>
