<script setup lang="ts">
// Page controls for server-side lists (backend/app/paging.py): "Showing 21–40 of 247", Previous / Next,
// page numbers and, for full lists, a rows-per-page choice. The parent reloads when page or pageSize changes;
// its filters stay as they are.
const props = defineProps<{ total: number, label: string, sizes?: number[], compact?: boolean }>()
const page = defineModel<number>('page', { required: true })
const pageSize = defineModel<number>('pageSize', { required: true })

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / pageSize.value)))
const first = computed(() => props.total ? (page.value - 1) * pageSize.value + 1 : 0)
const last = computed(() => Math.min(props.total, page.value * pageSize.value))
// 1 … 4 5 6 … 13: the first, the last and the pages next to the current one.
const numbers = computed(() => {
  const keep = new Set([1, pageCount.value, page.value - 1, page.value, page.value + 1])
  const list: (number | '…')[] = []
  for (let n = 1; n <= pageCount.value; n++) {
    if (keep.has(n)) list.push(n)
    else if (list[list.length - 1] !== '…') list.push('…')
  }
  return list
})
// A filter that shrinks the list can leave the page past the end: go to the last page that exists.
watch(pageCount, (count) => { if (page.value > count) page.value = count })

function setSize(event: Event) {
  pageSize.value = Number((event.target as HTMLSelectElement).value)
  page.value = 1
}
</script>

<template>
  <nav v-if="total > 0" class="pager" :class="{ compact }" :aria-label="`${label} pages`">
    <span class="shown" aria-live="polite">Showing {{ first }}–{{ last }} of {{ total }}</span>
    <div v-if="pageCount > 1" class="pages">
      <button type="button" class="secondary" :disabled="page === 1" aria-label="Previous page" @click="page--">
        <FlowIcon name="left" /><span v-if="!compact">Previous</span>
      </button>
      <template v-if="!compact">
        <template v-for="(n, index) in numbers" :key="index">
          <span v-if="n === '…'" class="gap">…</span>
          <button v-else type="button" :class="{ secondary: n !== page }" :aria-current="n === page ? 'page' : undefined"
                  :aria-label="`Page ${n}`" @click="page = n">{{ n }}</button>
        </template>
      </template>
      <span v-else class="gap">{{ page }} / {{ pageCount }}</span>
      <button type="button" class="secondary" :disabled="page === pageCount" aria-label="Next page" @click="page++">
        <span v-if="!compact">Next</span><FlowIcon name="right" />
      </button>
    </div>
    <label v-if="sizes?.length" class="size">Rows
      <select :value="pageSize" :aria-label="`${label} rows per page`" @change="setSize">
        <option v-for="size in sizes" :key="size" :value="size">{{ size }}</option>
      </select>
    </label>
  </nav>
</template>

<style scoped>
.pager { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; font-size: 14px; }
.pager.compact { justify-content: center; font-size: 14px; }
.shown { color: var(--muted); }
.pages { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.pages button { min-height: 34px; min-width: 34px; padding: 4px 10px; }
.compact .pages button { min-height: 30px; min-width: 30px; padding: 2px 6px; }
.gap { color: var(--muted); padding: 0 4px; }
.size { display: flex; align-items: center; gap: 6px; font-weight: 500; color: var(--muted); }
.size select { min-height: 34px; padding: 4px 8px; }
</style>
