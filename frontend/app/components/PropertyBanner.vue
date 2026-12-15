<script setup lang="ts">
defineProps<{ welcome?: boolean }>()
</script>

<template>
  <div class="banner" :class="{ welcome }">
    <img src="~/assets/residensi-blue.png" alt="" class="art" fetchpriority="high">
    <FlowBrand v-if="welcome" />
    <div class="property">
      <p class="name">Residensi</p>
      <p class="meta">2 blocks <span aria-hidden="true">•</span> 200 units</p>
    </div>
  </div>
</template>

<style scoped>
.banner {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-height: clamp(138px, 13.2vw, 220px);
  padding: 18px max(3.7vw, (100vw - 1430px)/2);
  background: linear-gradient(104deg, #ffffff26, transparent 65%), linear-gradient(#a7d9ff, #daf0ff);
  color: #081536;
}
.art {
  position: absolute;
  z-index: -1;
  width: min(59%, 970px);
  height: 100%;
  right: max(0px, (100vw - 1730px)/2);
  bottom: 0;
  object-fit: cover;
  object-position: center 54%;
  mask-image: linear-gradient(to right, transparent, #000 18%);
}
.name { font-size: clamp(42px, 4.45vw, 68px); line-height: 1.12; font-weight: 800; letter-spacing: -.048em; }
.meta { font-size: clamp(17px, 1.7vw, 26px); font-weight: 530; margin-top: 5px; }
.meta span { margin-inline: .5em; }
.welcome { background: linear-gradient(#eff9ff, #a7d9ff 58%); min-height: 540px; justify-content: start; padding: 36px; gap: 48px; }
.welcome .name { font-size: 54px; }
.welcome .meta { font-size: 21px; }
.welcome .art { width: 150%; height: 53%; right: -8%; mask-image: linear-gradient(transparent, #000 19%); }
@media (min-width: 1731px) {
  .art { mask-image: linear-gradient(to right, transparent, #000 18%, #000 86%, transparent); }
}
@media (max-width: 850px) {
  .banner { min-height: 138px; padding: 20px 24px; }
  .banner .art { width: 68%; right: 0; }
  .welcome { min-height: 192px; gap: 16px; }
  .welcome .art { mask-image: linear-gradient(to right, transparent, #000 36%); width: 86%; height: 100%; right: -6%; }
  .welcome .name { font-size: 40px; }
  .welcome .meta { font-size: 16px; }
}
@media (max-width: 580px) {
  .banner { padding: 18px 16px; justify-content: start; min-height: 143px; }
  .banner .art { width: 95%; height: 88%; right: -12%; mask-image: linear-gradient(90deg, transparent 14%, #000 45%), linear-gradient(transparent, #000 20%); mask-composite: intersect; }
  .name, .welcome .name { font-size: clamp(28px, 8vw, 38px); }
  .meta, .welcome .meta { font-size: 14px; }
  .meta span { margin-inline: .1em; }
  .welcome { min-height: 195px; gap: 13px; }
  .welcome .art { height: 68%; }
}
</style>
