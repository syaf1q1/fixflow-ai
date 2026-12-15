<script setup lang="ts">
defineProps<{ welcome?: boolean }>()
const formatter = new Intl.DateTimeFormat('en-MY', {
  timeZone: 'Asia/Kuala_Lumpur', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
})
const today = ref(formatter.format(new Date()))
let timer: ReturnType<typeof setInterval>
onMounted(() => { timer = setInterval(() => { today.value = formatter.format(new Date()) }, 60_000) })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="banner" :class="{ welcome }">
    <img src="~/assets/residensi.svg" alt="" class="art">
    <FlowBrand v-if="welcome" />
    <div class="property">
      <span v-if="!welcome" class="date"><FlowIcon name="calendar" />{{ today }}</span>
      <p class="name">Residensi</p>
      <div class="meta">
        <span><FlowIcon name="building" />2 blocks</span>
        <span><FlowIcon name="door" />200 units</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.banner {
  --mist: light-dark(#e2f1e9, #143531);
  isolation: isolate; position: relative; overflow: hidden;
  display: flex; flex-direction: column; justify-content: center;
  background: var(--mist); color: light-dark(#245548, #d4ede3);
  min-height: clamp(160px, 18vw, 224px); padding: 24px clamp(20px, 3.4vw, 46px); border-radius: var(--radius);
}
.art { position: absolute; inset: 0 0 0 auto; z-index: -2; width: 72%; height: 100%; }
.banner::before, .banner::after { content: ''; position: absolute; inset: 0; z-index: -1; }
.banner::before { background: light-dark(transparent, #062b3438); }
.banner::after { background: linear-gradient(90deg, var(--mist) 28%, transparent 53%); }
.name { font: 500 clamp(34px, 4.3vw, 54px)/1.14 Georgia, serif; letter-spacing: -.045em; color: light-dark(#113f36, #edf9f4); margin: 9px 0 15px; }
.date, .meta, .meta span { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 500; }
.meta span + span { margin-left: 8px; border-left: 1px solid #7a968e80; padding-left: 16px; }
.welcome { border-radius: 0; min-height: 540px; padding: 40px; justify-content: start; gap: 48px; }
.welcome .name { font-size: clamp(36px,4vw,49px); }
.welcome .art { height: 58%; width: 192%; inset: auto -10% 0 auto; }
.welcome::after { background: linear-gradient(180deg, var(--mist) 43%, transparent 64%); }
@media (max-width: 850px) {
  .banner:not(.welcome) .art { width: 78%; }
  .banner:not(.welcome)::after { background: linear-gradient(90deg, var(--mist) 30%, transparent 58%); }
  .date, .meta span { font-size: 12px; }
  .welcome { min-height: 210px; padding: 26px; gap: 14px; }
  .welcome .art { height: 100%; width: 85%; right: -7%; }
  .welcome::after { background: linear-gradient(90deg, var(--mist) 32%, transparent 67%); }
  .welcome .name { font-size: 34px; }
}
@media (max-width: 610px) {
  .banner, .welcome { min-height: 174px; padding: 18px; justify-content: start; gap: 6px; }
  .banner:not(.welcome) .art, .welcome .art { width: 112%; height: 76%; inset: auto -15% 0 auto; mask-image: linear-gradient(180deg, transparent, #000 20%); }
  .banner:not(.welcome)::after, .welcome::after { background: linear-gradient(180deg,var(--mist) 19%, transparent 49%), linear-gradient(90deg,var(--mist) 5%,transparent 76%); }
  .name, .welcome .name { font-size: clamp(24px, 7vw, 31px); margin: 7px 0; }
  .welcome { min-height: 196px; }
  .meta { flex-direction: column; align-items: start; gap: 4px; }
  .meta span + span { margin: 0; border: none; padding: 0; }
  .meta .icon { width: 15px; }
}
</style>
