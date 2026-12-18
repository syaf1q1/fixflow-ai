<script setup lang="ts">
const props = defineProps<{ days: { day: string, count: number }[] }>()
const id = useId()
const format = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'Asia/Kuala_Lumpur' })
const label = (iso: string) => format.format(new Date(iso + 'T00:00:00+08:00'))
const peak = computed(() => Math.max(0, ...props.days.map(d => d.count)))
const top = computed(() => Math.max(4, Math.ceil(peak.value / 4) * 4))
const points = computed(() => props.days.map((d, i) => ({
  date: label(d.day), count: d.count,
  x: props.days.length < 2 ? 50 : i * 100 / (props.days.length - 1),
  y: 100 - d.count * 100 / top.value,
})))
const line = computed(() => points.value.map(p => p.x + ',' + p.y).join(' '))
const labels = computed(() => {
  const step = Math.max(1, Math.ceil((points.value.length - 1) / 6))
  return points.value.filter((_, i) => i === points.value.length - 1 || (i % step === 0 && i < points.value.length - step / 2))
})
const cursor = ref<number | null>(null)
const selected = computed(() => cursor.value === null ? undefined : points.value[cursor.value])
function locate(event: PointerEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  cursor.value = Math.round(Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * (points.value.length - 1))
}
watch(() => props.days, () => { cursor.value = null })
</script>

<template>
  <div v-if="points.length" class="chart">
    <div class="plot" @pointermove="locate" @pointerdown="locate" @pointerleave="cursor = null">
      <div v-for="n in 5" :key="n" class="guide" :style="{ top: (n-1)*25 + '%' }">{{ top * (5-n) / 4 }}</div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" :aria-label="'Daily reports, highest ' + peak">
        <defs>
          <linearGradient :id="id" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--gold)" stop-opacity=".38" />
            <stop offset="100%" stop-color="var(--gold)" stop-opacity=".025" />
          </linearGradient>
        </defs>
        <polygon v-if="points.length > 1" :points="'0,100 ' + line + ' 100,100'" :fill="'url(#' + id + ')'" />
        <polyline :points="line" stroke="var(--gold-line)" stroke-width="2.3" stroke-linejoin="round" fill="none" vector-effect="non-scaling-stroke" />
      </svg>
      <template v-if="points.length < 12">
        <i v-for="p in points" :key="p.date" class="point" :style="{ left: p.x + '%', top: p.y + '%' }" />
      </template>
      <span v-for="p in labels" :key="p.x" class="x-label" :style="{ left: p.x + '%' }">{{ p.date }}</span>
      <input type="range" aria-label="Inspect daily reports" :min="0" :max="points.length - 1" :value="cursor ?? 0"
             :aria-valuetext="selected ? selected.date + ', ' + selected.count + ' reports' : undefined"
             @focus="cursor ??= 0" @blur="cursor = null" @input="cursor = Number(($event.target as HTMLInputElement).value)">
      <div v-if="selected" class="cursor" :style="{ left: selected.x + '%' }">
        <i class="point" :style="{ top: selected.y + '%' }" />
        <span class="tip" :class="{ flip: selected.x > 55 }">{{ selected.date }} · {{ selected.count }} {{ selected.count === 1 ? 'report' : 'reports' }}</span>
      </div>
    </div>
  </div>
  <p v-else class="hint">No reports in this period.</p>
</template>

<style scoped>
.chart { container-type: inline-size; font-size: 13.5px; color: var(--muted); padding: 12px 20px 25px 30px; }
.plot { height: var(--plot-height, 155px); position: relative; cursor: crosshair; }
.guide { position: absolute; left: 0; width: 100%; text-indent: -25px; line-height: 0; border-top: 1px dashed var(--line); }
svg, input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; }
input { opacity: 0; cursor: crosshair; padding: 0; }
.plot:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: 6px; }
.x-label { position: absolute; top: calc(100% + 8px); transform: translateX(-50%); white-space: nowrap; }
.cursor { position: absolute; top: 0; bottom: 0; border-left: 1px dashed var(--accent); pointer-events: none; }
.point { position: absolute; width: 8px; height: 8px; border-radius: 50%; background: white; border: 2px solid var(--gold-line); transform: translate(-50%,-50%); }
.cursor .point { background: var(--gold-line); border-color: white; box-shadow: 0 0 0 3px #ffb32944; width: 11px; height: 11px; }
.tip { position: absolute; top: 0; left: 8px; background: var(--ink); color: white; padding: 6px 10px; border-radius: 7px; white-space: nowrap; }
.tip.flip { left: auto; right: 8px; }
@container (max-width: 370px) {
  .x-label:nth-of-type(even):not(:last-of-type) { display: none; }
  .x-label:nth-last-of-type(2):nth-of-type(odd):not(:first-of-type) { display: none; }
}
@media print {
  .cursor, input { display: none; }
  .chart { print-color-adjust: exact; }
}
</style>
