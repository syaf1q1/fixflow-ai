<script setup lang="ts">
// One-colour horizontal bars for a count per group (FR-34). The number is written next to every bar, so the
// list is also its own table; hovering a row shows the share of the total.
const props = defineProps<{ rows: { key: string, count: number }[], labels?: Record<string, string> }>()

const total = computed(() => props.rows.reduce((sum, row) => sum + row.count, 0))
const biggest = computed(() => Math.max(1, ...props.rows.map(row => row.count)))

function label(key: string): string {
  if (props.labels?.[key]) return props.labels[key]
  if (key === 'not_set') return 'Not sorted yet'
  return key.charAt(0).toUpperCase() + key.slice(1).replaceAll('_', ' ')
}
function share(count: number): string {
  return total.value ? `${Math.round(100 * count / total.value)}%` : '0%'
}
</script>

<template>
  <p v-if="!rows.length" class="hint">Nothing in this period.</p>
  <ul v-else class="bars">
    <li v-for="row in rows" :key="row.key" :title="`${label(row.key)}: ${row.count} (${share(row.count)} of ${total})`">
      <span class="name">{{ label(row.key) }}</span>
      <span class="track"><span class="fill" :style="{ width: `${100 * row.count / biggest}%` }" /></span>
      <span class="value">{{ row.count }} <small>{{ share(row.count) }}</small></span>
    </li>
  </ul>
</template>

<style scoped>
.bars { list-style: none; padding: 0; display: grid; gap: 4px; }
.bars li {
  display: grid; grid-template-columns: minmax(90px, 34%) minmax(0, 1fr) 72px; align-items: center; gap: 10px;
  padding: 4px 6px; border-radius: 8px; font-size: 14px;
}
.bars li:hover { background: var(--soft); }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.track { height: 12px; }
.fill { display: block; height: 100%; min-width: 2px; background: var(--accent); border-radius: 0 4px 4px 0; }
.value { text-align: right; font-weight: 500; }
.value small { color: var(--muted); font-weight: 500; margin-left: 4px; }
</style>
