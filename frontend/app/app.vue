<script setup lang="ts">
const { user, logout } = useAuth()
const isStaff = computed(() => user.value?.role === 'staff' || user.value?.role === 'admin')
</script>

<template>
  <div class="shell">
    <header v-if="user" class="topbar">
      <strong>FixFlow AI</strong>
      <nav>
        <template v-if="isStaff">
          <NuxtLink to="/">Tickets</NuxtLink>
          <NuxtLink to="/renovations">Renovations</NuxtLink>
        </template>
        <NuxtLink v-if="user.role === 'contractor'" to="/jobs">My jobs</NuxtLink>
        <NuxtLink v-if="user.role === 'admin'" to="/users">Accounts</NuxtLink>
      </nav>
      <span class="who">{{ user.email }} ({{ user.role }})</span>
      <button type="button" @click="logout">Log out</button>
    </header>
    <main>
      <NuxtPage />
    </main>
  </div>
</template>

<style>
/* Plain styles until Tailwind is added on Day 4. */
body { margin: 0; font-family: system-ui, sans-serif; color: #1f2933; background: #f5f7fa; }
.shell main { max-width: 1100px; margin: 0 auto; padding: 24px; }
.topbar { display: flex; align-items: center; gap: 20px; padding: 12px 24px; background: #1e3a5f; color: #fff; }
.topbar nav { display: flex; gap: 16px; flex: 1; }
.topbar a { color: #dbe7f5; text-decoration: none; }
.topbar a.router-link-exact-active { color: #fff; font-weight: 600; text-decoration: underline; }
.topbar .who { font-size: 14px; color: #dbe7f5; }
button { padding: 8px 14px; border: 1px solid #1e3a5f; border-radius: 6px; background: #1e3a5f; color: #fff; cursor: pointer; }
button.secondary { background: #fff; color: #1e3a5f; }
button:disabled { opacity: 0.6; cursor: default; }
input, select { padding: 8px; border: 1px solid #c4cdd5; border-radius: 6px; font: inherit; }
.card { background: #fff; border: 1px solid #e1e6eb; border-radius: 10px; padding: 24px; }
.form { display: grid; gap: 14px; }
.form label { display: grid; gap: 6px; font-size: 14px; }
.error { color: #b42318; background: #fef3f2; border: 1px solid #fecdca; padding: 10px; border-radius: 6px; }
.ok { color: #05603a; background: #ecfdf3; border: 1px solid #abefc6; padding: 10px; border-radius: 6px; }
.hint { font-size: 13px; color: #52606d; }
table { width: 100%; border-collapse: collapse; background: #fff; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #e1e6eb; font-size: 14px; }
th { background: #f0f3f6; }
</style>
