<script setup lang="ts">
const props = defineProps<{
  title: string
  rows: TicketRow[]
  now: number
  expanded: boolean
  canExpand: boolean
}>()
const emit = defineEmits<{ toggle: [] }>()

const menu = ref<HTMLDetailsElement>()
const showPhotos = ref(true)
const page = ref(1)
const pageSize = computed(() => props.expanded ? 9 : 5)
const pageCount = computed(() => Math.max(1, Math.ceil(props.rows.length / pageSize.value)))
const visible = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return props.rows.slice(start, start + pageSize.value)
})
watch(pageCount, count => { page.value = Math.min(page.value, count) })
watch(() => props.expanded, () => { page.value = 1 })

function closeMenu(event?: Event) {
  if (menu.value && (!event || !menu.value.contains(event.target as Node))) menu.value.open = false
}
onMounted(() => document.addEventListener('click', closeMenu))
onBeforeUnmount(() => document.removeEventListener('click', closeMenu))
</script>

<template>
  <section class="lane" :class="{ expanded }" :aria-label="title">
    <header>
      <h2>{{ title }}</h2>
      <details ref="menu" @keydown.esc="closeMenu()">
        <summary :aria-label="title + ' options'"><FlowIcon name="more" /></summary>
        <div class="options">
          <button v-if="canExpand" @click="closeMenu(); emit('toggle')">
            {{ expanded ? 'Show all columns' : 'Expand column' }}
          </button>
          <button @click="closeMenu(); showPhotos = !showPhotos">
            {{ showPhotos ? 'Hide photos' : 'Show photos' }}
          </button>
        </div>
      </details>
    </header>
    <div v-if="rows.length" class="cards">
      <TicketCard v-for="row in visible" :key="row.id" :row="row" :now="now" :show-photos="showPhotos" />
    </div>
    <p v-else class="no-cards">No tickets in this column</p>
    <nav v-if="pageCount > 1" :aria-label="title + ' pages'">
      <button class="secondary" :disabled="page === 1" aria-label="Previous page" @click="page--"><FlowIcon name="left" /></button>
      <label>Page
        <select v-model="page" :aria-label="title + ' page'">
          <option v-for="n in pageCount" :key="n" :value="n">{{ n }}</option>
        </select>
        of {{ pageCount }}
      </label>
      <button class="secondary" :disabled="page === pageCount" aria-label="Next page" @click="page++"><FlowIcon name="right" /></button>
    </nav>
  </section>
</template>

<style scoped>
.lane {
  min-width: 0;
  background: linear-gradient(170deg, #e6eef9, #eff5fc 72%);
  border-radius: 18px;
  padding: 0 clamp(8px, .7vw, 12px) 12px;
}
header, h2, summary, nav, nav label { display: flex; align-items: center; }
header { justify-content: space-between; padding: 8px 4px 8px 10px; min-height: clamp(50px, 4.2vw, 66px); }
h2 { gap: 12px; font-size: clamp(19px, 1.65vw, 25px); font-weight: 760; letter-spacing: -.035em; }
h2::before { content: ''; border-radius: 50%; background: var(--dot, var(--accent)); width: .64em; height: .64em; }
details { position: relative; }
summary { list-style: none; width: 36px; height: 36px; justify-content: center; color: #30456a; border-radius: 8px; }
summary::-webkit-details-marker { display: none; }
summary:hover, details[open] summary { background: white; }
summary .icon { width: 22px; height: 22px; }
.options { display: grid; width: 176px; padding: 5px; position: absolute; top: 100%; right: 0; z-index: 2; border-radius: 11px; background: var(--panel); border: 1px solid var(--line); box-shadow: 0 5px 26px #17305920; }
.options button { background: transparent; color: var(--ink); font-weight: 500; justify-content: start; }
.options button:hover { background: var(--tint); color: var(--accent); }
.cards { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.expanded .cards { grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: start; }
.no-cards { text-align: center; color: var(--muted); padding: 30px 10px; border: 1px dashed #c3d4e9; border-radius: 12px; font-size: 14px; }
nav, nav label { justify-content: center; gap: 9px; font-size: 13px; }
nav { margin-top: 14px; }
nav button, nav select { min-height: 34px; padding: 5px 8px; }
@media (max-width: 890px) {
  .expanded .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 615px) {
  .expanded .cards { grid-template-columns: minmax(0, 1fr); }
}
@media (pointer: coarse) {
  nav button, nav select, summary { min-height: 44px; min-width: 44px; }
}
</style>
