<template>
  <span class="brand">
    <svg width="43" height="40" viewBox="0 0 46 42" aria-hidden="true" fill="currentColor">
      <path d="M2 37h42v2H2zM17 7l10-6v35H17zM29 2l9 6v28h-9zM4 17l11-6v25H4zM39 16l4 2v18h-4z" />
      <path d="M20 10l4-2m-4 7 4-2m-4 7 4-2m-4 7 4-2m-4 7 4-2M7 19l5-2m-5 7 5-2m-5 7 5-2m-5 7 5-2M31 9l4 2m-4 4 4 2m-4 4 4 2m-4 4 4 2" fill="none" stroke="white" stroke-width="1.8" />
    </svg>
    FixFlow AI
  </span>
</template>

<style scoped>
.brand { display: inline-flex; align-items: center; gap: 12px; color: var(--ink); font-size: clamp(22px, 2.05vw, 30px); font-weight: 800; letter-spacing: -.045em; white-space: nowrap; }
.brand svg { color: var(--accent); }
@media (max-width: 980px) {
  .brand { gap: 8px; }
  .brand svg { width: 34px; height: 32px; }
}
</style>
