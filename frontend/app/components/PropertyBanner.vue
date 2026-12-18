<script setup lang="ts">
// The open property's name in the top bar. With more than one property it opens a styled list to switch property
// (the browser's own select list looked out of place and drew a thick black box).
import type { PropertyInfo } from '~/composables/useProperty'

const props = defineProps<{ property: PropertyInfo }>()
const kinds: Record<string, string> = { condominium: 'Condominium', serviced_apartment: 'Serviced apartments', apartment: 'Apartments', semi_d: 'Semi-D houses', terrace: 'Terrace houses' }
const landed = computed(() => ['semi_d', 'terrace'].includes(props.property.kind))
const { state, select } = useProperty()
const route = useRoute()
const error = ref('')
const switching = ref(false)
const open = ref(false)
const root = ref<HTMLElement>()
const list = ref<HTMLElement>()
const many = computed(() => state.value.properties.length > 1)

async function toggle() {
  open.value = !open.value
  if (open.value) {
    await nextTick()
    list.value?.querySelector<HTMLElement>('[aria-selected=true]')?.focus()
  }
}
function close(focus = false) {
  open.value = false
  if (focus) root.value?.querySelector<HTMLElement>('.trigger')?.focus()
}

async function switchTo(id: number) {
  close(true)
  if (id === props.property.id) return
  switching.value = true
  error.value = ''
  try {
    // A ticket belongs to one specific JMB. Leave its details when switching JMB.
    await select(id, route.path.startsWith('/complaints/') ? '/' : undefined)
  } catch (e) {
    error.value = errorMessage(e, 'Unable to switch property. Please try again.')
  } finally {
    switching.value = false
  }
}

function keys(event: KeyboardEvent) {
  const items = [...(list.value?.querySelectorAll<HTMLElement>('[role=option]') ?? [])]
  const at = items.indexOf(document.activeElement as HTMLElement)
  if (event.key === 'Escape') { event.preventDefault(); close(true) }
  else if (event.key === 'ArrowDown') { event.preventDefault(); items[Math.min(at + 1, items.length - 1)]?.focus() }
  else if (event.key === 'ArrowUp') { event.preventDefault(); items[Math.max(at - 1, 0)]?.focus() }
  else if (event.key === 'Home') { event.preventDefault(); items[0]?.focus() }
  else if (event.key === 'End') { event.preventDefault(); items.at(-1)?.focus() }
  else if (event.key === 'Tab') close()
}

function outside(event: PointerEvent) {
  if (open.value && !root.value?.contains(event.target as Node)) close()
}
onMounted(() => document.addEventListener('pointerdown', outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
</script>

<template>
  <div ref="root" class="banner">
    <component :is="many ? 'button' : 'div'" class="trigger" :class="{ switchable: many, open }"
               :type="many ? 'button' : undefined" :disabled="many ? switching : undefined"
               :aria-haspopup="many ? 'listbox' : undefined" :aria-expanded="many ? open : undefined"
               :aria-label="many ? `Property: ${property.name}. Switch property` : undefined"
               @click="many && toggle()">
      <span class="title">
        <strong class="name">{{ property.name }}</strong>
        <FlowIcon v-if="many" name="down" class="chevron" />
      </span>
      <span class="meta">
        <b v-if="!property.active">Inactive · </b>
        {{ property.blocks }} {{ landed ? 'street' : 'block' }}{{ property.blocks === 1 ? '' : 's' }} ·
        {{ property.units }} {{ landed ? 'house' : 'unit' }}{{ property.units === 1 ? '' : 's' }}
        <span> · {{ kinds[property.kind] }}</span>
      </span>
    </component>
    <div v-if="open" class="menu" @keydown="keys">
      <p class="menu-head">Switch property</p>
      <ul ref="list" role="listbox" aria-label="Properties">
        <li v-for="p in state.properties" :key="p.id" role="option" tabindex="-1" :aria-selected="p.id === property.id"
            @click="switchTo(p.id)" @keydown.enter.prevent="switchTo(p.id)" @keydown.space.prevent="switchTo(p.id)">
          <span class="dot" :class="{ off: !p.active }" />
          <span class="text">
            <span class="option-name">{{ p.name }}</span>
            <small>{{ kinds[p.kind] ?? p.kind }}{{ p.active ? '' : ' · Inactive' }}</small>
          </span>
          <FlowIcon v-if="p.id === property.id" name="check" class="tick" />
        </li>
      </ul>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.banner { position: relative; min-width: 0; }
.trigger {
  display: grid; gap: 1px; min-width: 0; max-width: 100%; min-height: 0; padding: 5px 12px; margin: -5px 0;
  border: none; border-radius: 12px; background: transparent; color: var(--ink); font: inherit; text-align: left;
  justify-items: start; user-select: none;
}
button.trigger:hover:not(:disabled), button.trigger.open { background: #ffffffa6; color: var(--ink); }
button.trigger:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.title { display: flex; align-items: center; gap: 8px; font-size: 15px; min-width: 0; max-width: 100%; }
.name, .meta { text-overflow: ellipsis; white-space: nowrap; overflow: hidden; max-width: 100%; }
.name { font-weight: 600; }
.chevron { width: 15px; flex: none; transition: transform .15s; }
.open .chevron { transform: rotate(180deg); }
.meta { color: var(--muted); font-size: 13.5px; font-weight: 400; }
.meta b { color: var(--red); }

.menu {
  position: absolute; z-index: 60; top: calc(100% + 10px); left: 0; width: max(260px, 100%); max-height: min(420px, 70vh); overflow: auto;
  padding: 6px; background: var(--panel); border-radius: 14px; box-shadow: 0 12px 32px #1a222c2e, 0 0 0 1px #1a222c12;
}
.menu-head { padding: 6px 10px 4px; color: var(--muted); font-size: 13px; font-weight: 500; text-transform: uppercase; letter-spacing: .06em; }
ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
li { display: flex; align-items: center; gap: 10px; padding: 9px 10px; border-radius: 10px; cursor: pointer; user-select: none; }
li:hover, li:focus-visible { background: var(--soft); outline: none; }
li[aria-selected=true] { background: var(--tint); }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #008556; flex: none; }
.dot.off { background: #85908e; }
.text { display: grid; min-width: 0; flex: 1; }
.option-name { font-size: 15px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.text small { color: var(--muted); font-size: 13px; }
.tick { width: 17px; height: 17px; color: var(--gold-line); flex: none; }
.error { position: absolute; top: 110%; width: min(85vw, 300px); background: white; }
@media (max-width: 1170px) { .meta span { display: none; } }
</style>
