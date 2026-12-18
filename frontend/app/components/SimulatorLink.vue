<script setup lang="ts">
// Testing only: a shortcut to the Telegram Simulator (the Fake Telegram website, FR-53) with its unread count. It
// appears only when the backend has FAKE_TELEGRAM=on and this browser is on the computer running HuniOne; on a real
// server the check answers 404 and nothing is shown.
const api = useApi()
const href = String(useRuntimeConfig().public.apiBase).replace(/\/$/, '') + '/fake-telegram'
const shown = ref(false)
const unread = ref(0)
async function refresh() {
  try {
    unread.value = (await api<{ unread: number }>('/fake-telegram/api/unread')).unread
    shown.value = true
  } catch {
    shown.value = false
  }
}
let timer: ReturnType<typeof setInterval>
onMounted(() => {
  refresh()
  timer = setInterval(() => { if (!document.hidden && shown.value) refresh() }, 15000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <a v-if="shown" :href="href" target="_blank" rel="noopener" class="icon-button simulator"
     :aria-label="`Telegram Simulator (testing), ${unread} unread`" title="Telegram Simulator (testing only)">
    <FlowIcon name="send" /><b v-if="unread">{{ unread > 99 ? '99+' : unread }}</b>
  </a>
</template>

<style scoped>
.simulator {
  position: relative; display: grid; place-items: center; width: 40px; height: 40px; min-height: 40px; padding: 0;
  border-radius: 50%; background: var(--panel); color: #1d8fcf; text-decoration: none; flex: none;
}
.simulator:hover { background: #e3f2fb; color: #136a9c; }
.simulator .icon { width: 20px; height: 20px; margin: 1px 2px 0 0; }
.simulator b {
  position: absolute; top: -3px; right: -4px; min-width: 19px; height: 19px; padding: 0 5px; border-radius: 10px;
  display: grid; place-items: center; font-size: 12px; font-weight: 700; line-height: 1; color: white;
  border: 2px solid var(--bg); box-sizing: border-box; pointer-events: none;
  background: #1d8fcf;
}
</style>
