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
        <NuxtLink v-if="user.role === 'admin'" to="/audit">Audit log</NuxtLink>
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
/* Plain CSS (no Tailwind needed for one staff screen). */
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
textarea { width: 100%; box-sizing: border-box; padding: 8px; border: 1px solid #c4cdd5; border-radius: 6px; font: inherit; }
h1 { margin-top: 0; }
h2 { font-size: 17px; margin: 0 0 12px; }
h3 { font-size: 14px; margin: 14px 0 6px; }

/* Ticket monitoring screen */
.shell main:has(.table-wrap) { max-width: 1300px; }
.tiles { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 18px; }
.page-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.log-form { margin-bottom: 18px; }
.log-form textarea { width: 100%; margin-bottom: 8px; }
.log-form .filters input { min-width: 280px; }
.tile { display: grid; gap: 4px; text-align: left; padding: 14px; background: #fff; color: #1f2933; border: 1px solid #e1e6eb; border-radius: 10px; }
.tile .count { font-size: 28px; font-weight: 700; }
.tile.danger:not(.quiet) { background: #fef3f2; border-color: #f97066; color: #b42318; }
.tile.warn:not(.quiet) { background: #fffaeb; border-color: #fdb022; color: #93370d; }
.tabs { display: flex; gap: 6px; border-bottom: 2px solid #e1e6eb; margin-bottom: 12px; align-items: end; }
.tabs button { background: none; color: #52606d; border: none; border-bottom: 3px solid transparent; border-radius: 0; padding: 8px 12px; }
.tabs button.active { color: #1e3a5f; border-bottom-color: #1e3a5f; font-weight: 600; }
.tab-link { margin-left: auto; padding: 8px 12px; color: #1e3a5f; }
.filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.filters input[type=search] { min-width: 200px; flex: 1; }
.table-wrap { overflow-x: auto; }
td.preview { max-width: 260px; color: #3e4c59; }
td:first-child, td:nth-child(2), td:nth-child(3) { white-space: nowrap; }
tr.row-emergency td { background: #fef3f2; }
tr.row-overdue td:first-child { border-left: 4px solid #d92d20; }
td.overdue, dd.overdue { color: #b42318; font-weight: 700; }
.chip { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; background: #eef2f6; color: #364152; }
.chip.reports { background: #f4ebff; color: #53389e; margin-left: 4px; font-weight: 600; } /* FR-30: one problem, many reports */
.linked-note { border-left: 4px solid #7f56d9; }
.also-list { list-style: none; padding: 0; margin: 0; }
.also-list li { border-top: 1px solid #eaecf0; padding: 10px 0; }
.also-list .complaint-text { margin: 6px 0; }
.chip.u-emergency { background: #d92d20; color: #fff; font-weight: 700; }
.chip.u-high { background: #fdb022; color: #4e1d09; }
.chip.u-normal { background: #dbe7f5; color: #1e3a5f; }
.chip.u-low { background: #ecfdf3; color: #05603a; }

/* Ticket page */
.ticket-page .card { margin-bottom: 16px; }
.ticket-head { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.ticket-head h1 { margin: 0; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.complaint-text { font-size: 16px; white-space: pre-wrap; }
.photo { max-width: 100%; max-height: 320px; border-radius: 8px; border: 1px solid #e1e6eb; }
.facts { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 12px 0 0; font-size: 14px; }
.facts dt { color: #52606d; }
.facts dd { margin: 0; }
.reasons { margin: 0; padding-left: 18px; font-size: 14px; }
.rule { background: #f0f6ff; border-left: 4px solid #1e3a5f; padding: 8px 10px; font-size: 14px; }
.sent { white-space: pre-wrap; background: #f5f7fa; padding: 10px; border-radius: 6px; }
.action { display: grid; gap: 10px; align-content: start; }
.buttons { display: flex; gap: 10px; }
.danger-button { background: #b42318; border-color: #b42318; }
.job-line { border-top: 1px solid #e1e6eb; padding-top: 8px; }
.job-line:first-of-type { border-top: none; }
.job-card { margin-bottom: 16px; }
.job-card h2 { margin: 0; }
.job-card .action { margin-top: 14px; }
.job-emergency { border: 2px solid #d92d20; }
.reno-card { margin-bottom: 16px; }
.reno-card .action, .reno-card > .buttons { margin-top: 14px; }
.permit-check { margin-bottom: 18px; }
.permit-check .filters { margin-bottom: 0; }
.permit-check .ok, .permit-check .error { margin-top: 10px; }
.timeline { margin: 0; padding-left: 18px; font-size: 14px; display: grid; gap: 6px; }
.timeline .when { color: #52606d; margin-right: 8px; }
@media (max-width: 800px) {
  .tiles { grid-template-columns: repeat(2, 1fr); }
  .grid { grid-template-columns: 1fr; }
}
</style>
