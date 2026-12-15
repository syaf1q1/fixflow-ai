<template>
  <span class="brand">
    <svg width="32" height="35" viewBox="0 0 33 36" fill="none" aria-hidden="true">
      <path d="M1 32V11L15 3v29h-4V10l-6 3.5V32z" fill="currentColor" />
      <path d="M17 3l15 8.5V18l-11-5.8v4l8 4.2V25l-8-4.2V32h-4z" fill="currentColor" />
      <path d="M7 15l2-1v18H7zM23 25l4 2v5h-4z" fill="var(--accent)" />
    </svg>
    <span>FixFlow <em>AI</em></span>
  </span>
</template>

<style scoped>
.brand { display: inline-flex; align-items: center; gap: 8px; color: var(--ink); font-size: 23px; font-weight: 750; letter-spacing: -1px; white-space: nowrap; }
.brand svg, .brand em { color: var(--teal); font-style: normal; }
</style>
