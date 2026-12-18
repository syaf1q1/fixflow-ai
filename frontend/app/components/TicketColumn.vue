<script setup lang="ts">
// One board column or one full list. The server sends one page already in queue order (backend/app/paging.py);
// `total` is the number of matching tickets, so every ticket can be reached page by page.
const props = defineProps<{
  title: string
  rows: TicketRow[]
  total: number
  now: number
  expanded: boolean
  canExpand: boolean
  sizes?: number[]
}>()
const emit = defineEmits<{ toggle: [] }>()
const page = defineModel<number>('page', { required: true })
const pageSize = defineModel<number>('pageSize', { required: true })

const menu = ref<HTMLDetailsElement>()
const showPhotos = ref(true)

function closeMenu(event?: Event) {
  if (menu.value && (!event || !menu.value.contains(event.target as Node))) menu.value.open = false
}
onMounted(() => document.addEventListener('click', closeMenu))
onBeforeUnmount(() => document.removeEventListener('click', closeMenu))
</script>

<template>
  <section class="lane" :class="{ expanded }" :aria-label="title">
    <header>
      <h2>{{ title }} <span class="total" :aria-label="`${total} tickets`">{{ total }}</span></h2>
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
      <TicketCard v-for="row in rows" :key="row.id" :row="row" :now="now" :show-photos="showPhotos" />
    </div>
    <p v-else class="no-cards">No tickets in this column</p>
    <PageNav v-model:page="page" v-model:page-size="pageSize" :total="total" :label="title"
             :sizes="sizes" :compact="!expanded" class="column-pages" />
  </section>
</template>

<style scoped>
.lane {
  min-width: 0;
  background: rgb(255 255 255 / 40%);
  border-radius: var(--radius);
  padding: 0 clamp(8px, .7vw, 12px) 12px;
}
header, h2, summary { display: flex; align-items: center; }
header { justify-content: space-between; padding: 6px 0 6px 5px; min-height: 50px; }
h2 { gap: 7px; font-size: clamp(15px, 1.15vw, 18px); font-weight: 500; letter-spacing: -.035em; }
h2::before { content: ''; border-radius: 50%; background: var(--dot, var(--accent)); width: 9px; height: 9px; flex: none; }
details { position: relative; }
summary { list-style: none; width: 36px; height: 36px; justify-content: center; color: var(--muted); border-radius: 8px; }
summary::-webkit-details-marker { display: none; }
summary:hover, details[open] summary { background: white; }
summary .icon { width: 22px; height: 22px; }
.options { display: grid; width: 176px; padding: 5px; position: absolute; top: 100%; right: 0; z-index: 2; border-radius: 11px; background: var(--panel); border: 1px solid var(--line); box-shadow: 0 5px 26px #17305920; }
.options button { background: transparent; color: var(--ink); font-weight: 500; justify-content: start; }
.options button:hover { background: var(--tint); color: var(--accent); }
.cards { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.expanded .cards { grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: start; }
.no-cards { text-align: center; color: var(--muted); padding: 30px 10px; border: 1px dashed #aeb4bc; border-radius: 12px; font-size: 14px; }
.total { font-size: 13.5px; font-weight: 500; color: var(--muted); background: white; border-radius: 999px; padding: 1px 9px; letter-spacing: 0; }
.column-pages { margin-top: 14px; }
@container workspace (max-width: 890px) {
  .expanded .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container workspace (max-width: 615px) {
  .expanded .cards { grid-template-columns: minmax(0, 1fr); }
}
@media (pointer: coarse) {
  summary { min-height: 44px; min-width: 44px; }
}
</style>
