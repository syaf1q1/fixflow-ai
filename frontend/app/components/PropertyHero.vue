<script setup lang="ts">
// The open property's photo banner on the Ticket board, in the same style as the Portfolio cards. One picture per
// building type from assets/properties.webp (top: condominium and apartments, middle: semi-D, bottom: terrace).
import type { PropertyInfo } from '~/composables/useProperty'

const props = defineProps<{ property: PropertyInfo, open?: number | null }>()
const KINDS: Record<string, string> = { condominium: 'Condominium', serviced_apartment: 'Serviced apartments', apartment: 'Apartment', semi_d: 'Semi-D', terrace: 'Terrace' }
const landed = computed(() => ['semi_d', 'terrace'].includes(props.property.kind))
const scene = computed(() => props.property.kind === 'semi_d' ? 'semi_d' : props.property.kind === 'terrace' ? 'terrace' : 'high')
</script>

<template>
  <section class="hero card" :aria-label="property.name">
    <div class="scene" :class="scene">
      <span class="type">{{ KINDS[property.kind] ?? property.kind }}{{ property.active ? '' : ' · Inactive' }}</span>
      <div class="title">
        <h2><FlowIcon name="pin" />{{ property.name }}</h2>
        <p v-if="property.address">{{ property.address }}</p>
      </div>
    </div>
    <dl class="figures">
      <div><dt>{{ landed ? 'Houses' : 'Units' }}</dt><dd>{{ property.units }}</dd></div>
      <div><dt>{{ landed ? 'Streets' : 'Blocks' }}</dt><dd>{{ property.blocks }}</dd></div>
      <div><dt>Open tickets</dt><dd>{{ open ?? '–' }}</dd></div>
      <div><dt>Code</dt><dd>{{ property.code }}</dd></div>
    </dl>
  </section>
</template>

<style scoped>
.hero { padding: 0; overflow: hidden; }
.scene {
  position: relative; height: clamp(130px, 13vw, 190px); display: flex; align-items: flex-end; padding: 16px 20px;
  color: white; isolation: isolate; overflow: hidden; background: #344353;
}
/* The sprite holds three 2:1 pictures; show the chosen one, cropped to the banner's middle */
.scene::before {
  content: ''; position: absolute; z-index: -1; left: 0; width: 100%; aspect-ratio: 2; top: 50%; transform: translateY(-58%);
  background: url('~/assets/properties.webp') center 0% / 100% auto no-repeat;
}
.scene.semi_d::before { background-position-y: 50%; }
.scene.terrace::before { background-position-y: 100%; }
.scene::after { content: ''; position: absolute; inset: 0; z-index: -1; background: linear-gradient(90deg, #101c2bcc 0%, #101c2b55 45%, transparent 75%), linear-gradient(transparent 40%, #101c2b99); }
.type { position: absolute; top: 14px; left: 16px; background: #fffffff0; color: var(--ink); font-size: 13.5px; font-weight: 500; padding: 4px 10px; border-radius: 7px; }
.title { display: grid; gap: 2px; text-shadow: 0 1px 8px #101c2b99; }
.scene, .scene * { user-select: none; -webkit-user-select: none; }
.title h2::selection, .title p::selection { background: transparent; }
.title h2 { display: flex; align-items: center; gap: 8px; font-size: clamp(22px, 2vw, 30px); color: white; letter-spacing: -.03em; }
.title h2 .icon { width: 22px; height: 22px; color: var(--gold); }
.title p { font-size: 14px; opacity: .92; }
.figures { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); margin: 0; padding: 12px 20px; gap: 10px; }
.figures dt { color: var(--muted); font-size: 13.5px; }
.figures dd { margin: 2px 0 0; font-size: 17px; font-weight: 700; }
@container workspace (max-width: 625px) {
  .figures { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .scene { height: 140px; }
}
</style>
