<script setup lang="ts">
defineProps<{ name: string }>()

const paths: Record<string, string> = {
  tag: 'M12 3h9v9L12 21a2 2 0 0 1-3 0L3 15a2 2 0 0 1 0-3zM16 8h.1',
  account: 'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2M2 10h20M6 15h4',
  helmet: 'M3 16v-2q0-6 6-8M15 6q6 2 6 8v2M9 12V5q0-1 1-1h4q1 0 1 1v7M2 16h20v4H2z',
  layers: 'M12 2 2 7l10 5 10-5zM2 12l10 5 10-5M2 17l10 5 10-5',
  send: 'M2 10 22 2l-8 20-3-9zM11 13 22 2',
  siren: 'M5 19v-5a7 7 0 0 1 14 0v5M3 20h18M12 2v2M4 5l2 2m14-2-2 2M1 12h1m20 0h1M9 15v-1a3 3 0 0 1 3-3',
  pin: 'M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 0 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  more: 'M5 12a1 1 0 1 1-2 0 1 1 0 1 1 2 0m8 0a1 1 0 1 1-2 0 1 1 0 1 1 2 0m8 0a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
  ticket: 'M3 5h18v5a2 2 0 0 0 0 4v5H3v-5a2 2 0 0 0 0-4zM15 5v2m0 4v2m0 4v2',
  hammer: 'M13 4l6 6-3 3-1-1-9 9-3-3 9-9-2-2-4 1 3-4 4-1zM17 12l2 2 3-3-2-2',
  users: 'M15 20v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0M16 4a3.5 3.5 0 0 1 0 7m2 3a5 5 0 0 1 4 5v1',
  history: 'M3 4v5h5M3 9a9.2 9.2 0 1 1 .5 7M12 7v6l3 2',
  bell: 'M18 9a6 6 0 0 0-12 0c0 5-2 6-3 8h18c-1-2-3-3-3-8M10 20q2 2 4 0',
  down: 'M6 9l6 6 6-6',
  right: 'M9 6l6 6-6 6',
  left: 'M15 6l-6 6 6 6',
  x: 'M6 6l12 12M6 18 18 6',
  calendar: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4m10-4v4M3 10h18M7 14h1m3 0h1m3 0h1m-9 3h1m3 0h1',
  building: 'M3 21V7h5m0 14V3h9v18m0-12h4v12H3M11 7h.1m2.9 0h.1m-3.1 4h.1m2.9 0h.1M11 15h.1m2.9 0h.1M12 21v-3h1v3',
  door: 'M3 21h18M5 21V4q0-1 1-1h12q1 0 1 1v17M14 12h1v1h-1z',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0M16 16l5 5',
  filter: 'M2 4h20l-8 9v8l-4-2v-6z',
  plus: 'M5 12h14M12 5v14', emergency: 'M10.3 4.5q1.7-3 3.4 0L22 19q1 2-1.8 2H3.8Q1 21 2 19zM12 9v5m0 3v.1',
  clipboard: 'M8 5H6a2 2 0 0 0-2 2v13q0 1 2 1h12q2 0 2-2V7a2 2 0 0 0-2-2h-2M8 3h8v4H8zM8 14l3 3 5-6',
  clock: 'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M12 7v5l3 2',
  spark: 'M10 4q1.2 8.3 8.5 9Q11 14 10 22 9 14 2 13 9 12 10 4M19 2v6m-3-3h6',
  lift: 'M3 3h18v18H3zM9 16V8m-3 3 3-3 2 3m4-3v8m-2-3 2 3 3-3',
  electrical: 'M13 2 4 14h7l-1 8 10-13h-8z',
  plumbing: 'M12 2C9 7 5 10 5 14a7 7 0 1 0 14 0c0-4-4-7-7-12zM9 15q0 2 2 2',
  facilities: 'M3 16q2.25-2 4.5 0t4.5 0 4.5 0 4.5 0M3 20q2.25-2 4.5 0t4.5 0 4.5 0 4.5 0M6 13V5a2 2 0 0 1 4 0M14 13V5a2 2 0 0 1 4 0M6 8h8m-8 4h8',
  security: 'M12 2Q7 5 4 5v7q0 6 8 10 8-4 8-10V5q-3 0-8-3M9 12l2 2 4-4',
  noise: 'M3 9h4l5-4v14l-5-4H3zM16 9q3 3 0 6m3-9q6 6 0 12',
  cleanliness: 'M4 6h16M6 6l1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7',
  high: 'M12 20V4m-7 7 7-7 7 7',
  normal: 'M2 10q4-4 10-1t10-1M2 17q4-4 10-1t10-1',
  check: 'M5 12l5 5 9-10',
  mail: 'M3 5h18v14H3zM3 5l9 8 9-8',
  photo: 'M3 4h18v16H3zM3 17l5-5 4 4 4-3 5 5M16 9a1.5 1.5 0 1 1-3 0 1.5 1.5 0 0 1 3 0',
  logout: 'M10 4H4v16h6M9 12h12m-5-5 5 5-5 5',
  briefcase: 'M3 7h18v14H3zM8 7V3h8v4M3 12h18M10 12v2h4v-2',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
}
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"
       stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name] || paths.ticket" />
  </svg>
</template>
