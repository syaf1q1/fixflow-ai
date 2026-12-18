<script setup lang="ts">
// FR-58: drop a pin to set a property's map location. Click the map (or drag the pin); the latitude and longitude
// boxes are filled in. Without a location yet it opens on the chosen state.
import 'leaflet/dist/leaflet.css'
import type { Map as LeafletMap, Marker } from 'leaflet'
import { STATE_AT } from '~/utils/malaysia'

const props = defineProps<{ latitude: string | number | null, longitude: string | number | null, state?: string }>()
const emit = defineEmits<{ pick: [latitude: number, longitude: number] }>()
const box = ref<HTMLElement>()
const failed = ref(false)
let L: typeof import('leaflet')
let map: LeafletMap | undefined
let pin: Marker | undefined

const point = computed<[number, number] | null>(() => {
  const lat = Number(props.latitude), lng = Number(props.longitude)
  return props.latitude !== '' && props.latitude !== null && props.longitude !== '' && props.longitude !== null
    && Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? [lat, lng] : null
})
const round = (n: number) => Math.round(n * 1e6) / 1e6

function place(at: [number, number]) {
  if (!map) return
  if (!pin) {
    const icon = L.divIcon({ className: 'drop-pin', html: '<span></span>', iconSize: [26, 26], iconAnchor: [13, 26] })
    pin = L.marker(at, { icon, draggable: true, keyboard: false }).addTo(map)
    pin.on('dragend', () => {
      const p = pin!.getLatLng()
      emit('pick', round(p.lat), round(p.lng))
    })
  } else pin.setLatLng(at)
}
function centre() {
  if (!map) return
  map.invalidateSize({ pan: false })
  if (point.value) map.setView(point.value, Math.max(map.getZoom(), 14), { animate: false })
  else map.setView(STATE_AT[props.state ?? ''] ?? [4.1, 109.5], props.state ? 8 : 5, { animate: false })
}

onMounted(async () => {
  try {
    L = await import('leaflet')
    if (!box.value) return
    // No zoom animation: a small form map jumps straight to the state or pin (an animation could stall half-way).
    map = L.map(box.value, { scrollWheelZoom: false, attributionControl: true, minZoom: 5, zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false })
    map.attributionControl.setPrefix(false)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map)
    map.on('click', event => emit('pick', round(event.latlng.lat), round(event.latlng.lng)))
    if (point.value) place(point.value)
    centre()
  } catch {
    failed.value = true
  }
})
watch(point, at => {
  if (!map) return
  if (at) {
    place(at)
    if (!map.getBounds().contains(at)) map.setView(at, Math.max(map.getZoom(), 14), { animate: false })
  } else {
    pin?.remove()
    pin = undefined
  }
})
watch(() => props.state, () => { if (!point.value) centre() })
onBeforeUnmount(() => { map?.remove(); map = undefined; pin = undefined })
</script>

<template>
  <div class="picker">
    <div ref="box" class="pick-map" role="application" aria-label="Map: click to place the property" />
    <p class="hint">{{ failed ? 'Map unavailable – type the latitude and longitude instead.' : 'Click the map to drop the pin (drag it to adjust). The latitude and longitude fill in.' }}</p>
  </div>
</template>

<style scoped>
.picker { display: grid; gap: 5px; min-width: 0; }
.pick-map { height: 230px; border-radius: 12px; overflow: hidden; background: #f3f4f4; cursor: crosshair; border: 1px solid var(--field); }
.pick-map :deep(.leaflet-tile-pane) { filter: grayscale(.6) brightness(1.05); }
.pick-map :deep(.leaflet-control-attribution) { font-size: 12px; }
.pick-map :deep(.drop-pin span) {
  display: block; width: 26px; height: 26px; background: #15201d; border: 3px solid var(--gold); border-radius: 50% 50% 50% 0;
  transform: rotate(-45deg); box-shadow: 0 3px 8px #0005; cursor: grab;
}
.hint { font-size: 13.5px; }
</style>
