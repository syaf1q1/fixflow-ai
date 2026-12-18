<script setup lang="ts">
// FR-55 + FR-58: Interactive Property Map with State-Based Navigation (HQ only).
// Level 1 Malaysia: one amber marker per state with how many properties it has (a red badge counts emergencies).
// Level 2 State: click a state (or choose it in "All states") and the map zooms to its properties, with a summary.
// Level 3 Property: click a property and the map zooms to it and shows its summary first; "Open dashboard" enters it
// (Option B). The breadcrumb (Malaysia › State › Property) goes back a level; the place is remembered for this tab,
// so Back to HQ returns to it. The parent shows only the chosen state's property cards (region event).
import 'leaflet/dist/leaflet.css'
import type { LatLngBoundsExpression, Map as LeafletMap, Marker, PointExpression, TileLayer } from 'leaflet'
import { STATE_AT, stateLabel } from '~/utils/malaysia'

export interface MapProperty {
  id: number, name: string, kind: string, units: number, blocks?: number, open: number, emergency: number
  overdue: number, collection_rate: number | null, status: 'ok' | 'attention' | 'emergency' | 'holiday' | 'inactive'
  latitude: number | null, longitude: number | null, state?: string | null, city?: string | null, active?: boolean
  office_closed?: boolean, holiday_title?: string | null, reopens_on?: string | null
}
const props = defineProps<{ properties: MapProperty[], kinds: Record<string, string>, busy?: boolean }>()
const emit = defineEmits<{ open: [id: number], region: [state: string | null] }>()

// FR-55 + FR-56: green operating normally, amber pending attention, red emergency (shown even while the office is
// closed), blue office closed for a holiday, grey inactive. Charcoal marks the property being looked at.
const COLOURS = { ok: '#008556', attention: '#eda300', emergency: '#da403f', holiday: '#2f6fd6', inactive: '#85908e' }
const LABELS = { ok: 'Operating normally', attention: 'Needs attention', emergency: 'Emergency complaint', holiday: 'Office closed', inactive: 'Inactive' }
const MEMORY = 'hunione.hqMap.' + useAuth().user.value?.id
let restored = false  // nothing is saved before the remembered place has been read back
const day = (iso?: string | null) => iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso + 'T00:00:00')) : ''
const landed = (p: MapProperty) => ['semi_d', 'terrace'].includes(p.kind)
const box = ref<HTMLElement>()
const tools = ref<HTMLElement>()
const stage = ref<HTMLElement>()
const wideMap = ref<HTMLDialogElement>()
const expandButton = ref<HTMLButtonElement>()
const closeButton = ref<HTMLButtonElement>()
const expanded = ref(false)
const search = ref('')
const kind = ref('')
const status = ref('')
const region = ref<string | null>(null)
const selected = ref<MapProperty | null>(null)
const loadingFailed = ref(false)
const ready = ref(false)
const tilesMissing = ref(false)
const minZoom = 3
const maxZoom = 18
const zoom = ref(9)
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

type Located = MapProperty & { latitude: number, longitude: number }
function located(p: MapProperty): p is Located {
  return p.latitude != null && Math.abs(p.latitude) <= 90 && p.longitude != null && Math.abs(p.longitude) <= 180
}
const types = computed(() => [...new Set(props.properties.map(p => p.kind))])
const matches = computed(() => props.properties.filter(p =>
  (!kind.value || p.kind === kind.value) && (!status.value || p.status === status.value)
  && p.name.toLowerCase().includes(search.value.trim().toLowerCase())))
const filtered = computed(() => !!(kind.value || status.value || search.value.trim()))

interface StateGroup { name: string, properties: MapProperty[], units: number, open: number, emergency: number, closed: number }
// Every state with at least one (matching) property, biggest first. Properties without a state are left out here and
// shown on their own at the Malaysia level.
const groups = computed<StateGroup[]>(() => {
  const by = new Map<string, MapProperty[]>()
  for (const p of matches.value) if (p.state) by.set(p.state, [...(by.get(p.state) ?? []), p])
  return [...by].map(([name, list]) => ({
    name, properties: list, units: list.reduce((n, p) => n + p.units, 0), open: list.reduce((n, p) => n + p.open, 0),
    emergency: list.reduce((n, p) => n + p.emergency, 0), closed: list.filter(p => p.office_closed).length,
  })).sort((a, b) => b.properties.length - a.properties.length || a.name.localeCompare(b.name))
})
const allStates = computed(() => [...new Set(props.properties.map(p => p.state).filter(Boolean) as string[])].sort())
const current = computed(() => groups.value.find(g => g.name === region.value) ?? null)
const inRegion = computed(() => region.value ? matches.value.filter(p => p.state === region.value) : matches.value)
const stateless = computed(() => matches.value.filter(p => !p.state && located(p)) as Located[])
const points = computed(() => inRegion.value.filter(located))
const hasPins = computed(() => region.value ? points.value.length > 0 : groups.value.length + stateless.value.length > 0)
const statusTitle = (p: MapProperty) => p.status === 'attention' ? 'Overdue tickets or late maintenance'
  : p.status === 'holiday' ? `Office closed – ${p.holiday_title ?? 'holiday'}` : LABELS[p.status]
const place = (p: MapProperty) => [p.city, p.state && stateLabel(p.state)].filter(Boolean).join(', ')

const markers = new Map<string, Marker>()
let L: typeof import('leaflet')
let map: LeafletMap | undefined
let layer: TileLayer | undefined
let resize: ResizeObserver | undefined

// Room the floating controls take, so zooming never hides a marker under them.
function insets(): { topLeft: PointExpression, bottomRight: PointExpression } {
  const top = (tools.value?.offsetHeight ?? 40) + 70
  const bottom = stage.value?.querySelector<HTMLElement>('.state-summary, .legend.country')?.offsetHeight ?? 40
  return { topLeft: [46, top], bottomRight: [70, bottom + 50] }
}
function move(bounds: LatLngBoundsExpression, maxZ: number, animate: boolean, duration: number) {
  if (!map) return
  const { topLeft, bottomRight } = insets()
  const options = { paddingTopLeft: topLeft, paddingBottomRight: bottomRight, maxZoom: maxZ }
  if (animate && !reducedMotion.matches) map.flyToBounds(bounds, { ...options, duration })
  else map.fitBounds(bounds, { ...options, animate: false })
}

// Level 1: every state's marker (and any property with no state yet).
function showCountry(animate = true) {
  const spots: [number, number][] = [
    ...groups.value.map(g => STATE_AT[g.name]).filter(Boolean) as [number, number][],
    ...stateless.value.map(p => [p.latitude, p.longitude] as [number, number]),
  ]
  if (!map || !spots.length) return
  move(L.latLngBounds(spots), spots.length > 1 ? 8.5 : 7.5, animate, .7)
}
// Level 2: the chosen state's properties.
function showRegion(animate = true) {
  if (!map || !region.value) return
  const spots = points.value.map(p => [p.latitude, p.longitude] as [number, number])
  const centre = STATE_AT[region.value]
  if (spots.length) move(L.latLngBounds(spots), 12, animate, .7)
  else if (centre) {
    if (animate && !reducedMotion.matches) map.flyTo(centre, 9, { duration: .7 })
    else map.setView(centre, 9, { animate: false })
  }
}
function showLevel(animate = true) {
  if (selected.value && located(selected.value)) zoomToProperty(selected.value, animate)
  else if (region.value) showRegion(animate)
  else showCountry(animate)
}

async function chooseState(name: string | null, animate = true) {
  if (name !== region.value) tilesMissing.value = false
  selected.value = null
  region.value = name
  drawMarkers()
  await nextTick()  // the state summary is on screen, so the zoom leaves room for it
  showLevel(animate)
}
// Level 3: zoom to the property and show its summary first (Option B).
async function inspect(p: MapProperty) {
  if (!map) return
  if (region.value !== (p.state || null)) {
    region.value = p.state || null
    drawMarkers()
  }
  selected.value = p
  markChosen()
  await nextTick()
  showLevel()
  closeButton.value?.focus({ preventScroll: true })
}
function zoomToProperty(p: Located, animate: boolean) {
  if (!map) return
  // At phone widths the summary sits below the marker. Aim for the visible part of the map.
  const size = map.getSize()
  const card = stage.value?.querySelector<HTMLElement>('.map-card')
  const crumbs = stage.value?.querySelector<HTMLElement>('.crumbs')
  const top = crumbs ? crumbs.offsetTop + crumbs.offsetHeight : 0
  const dx = size.x >= 560 ? Math.min(size.x * .2, 170) : 0
  const dy = size.x < 560 && card ? (top + card.offsetTop - size.y) / 2 + 12 : 0
  const target = 15
  const centre = map.unproject(map.project([p.latitude, p.longitude], target).subtract([dx, dy]), target)
  if (animate && !reducedMotion.matches) map.flyTo(centre, target, { duration: .5 })
  else map.setView(centre, target, { animate: false })
}
function preview(p: MapProperty) {
  if (loadingFailed.value) return openDashboard(p.id)
  stage.value?.scrollIntoView({ block: 'nearest' })
  inspect(p)
}
function closeDetails() {
  const id = selected.value?.id
  selected.value = null
  markChosen()
  nextTick(() => showLevel())
  if (id !== undefined) markers.get('p' + id)?.getElement()?.focus({ preventScroll: true })
}
function back(event: KeyboardEvent) {
  if (!selected.value && !region.value) return
  event.preventDefault()
  if (selected.value) closeDetails()
  else chooseState(null)
}
function clearFilters() {
  search.value = kind.value = status.value = ''
}
function reset() {
  clearFilters()
  chooseState(null)
}
function openDashboard(id: number) {
  if (props.busy) return
  if (expanded.value) wideMap.value?.close()
  emit('open', id)
}

// Keep labels inside the map on both sides and hide labels that would overlap (they show on hover/focus).
type Box = { l: number, r: number, t: number, b: number }
function layoutLabels() {
  if (!map) return
  const { x: width, y: height } = map.getSize()
  zoom.value = map.getZoom()
  const occupied: { x: number, y: number, west: boolean }[] = []
  const taken: Box[] = []  // screen boxes already used by circles and names
  const top = (tools.value?.offsetHeight ?? 40) + 42
  const bottom = height - (stage.value?.querySelector<HTMLElement>('.legend.country')?.offsetHeight ?? 40) - 48
  for (const marker of markers.values()) {
    const el = marker.getElement()
    if (!el) continue
    const point = map.latLngToContainerPoint(marker.getLatLng())
    const x = point.x
    let y = point.y
    // When East and West Malaysia fit together the state circles can hide one another.
    // Offset only the display, keeping the true coordinates for zooming and navigation.
    if (el.classList.contains('state-marker')) {
      if (x >= 0 && x <= width && y >= 0 && y <= height) {
        for (let row = 0; row <= occupied.length * 2; row++) {
          const offset = Math.ceil(row / 2) * (row % 2 ? -48 : 48)
          const candidate = point.y + offset
          if (candidate < top || candidate > bottom) continue
          if (occupied.every(o => Math.abs(o.x - x) >= 46 || Math.abs(o.y - candidate) >= 46)) {
            y = candidate
            break
          }
        }
      }
      const shift = y - point.y
      el.style.translate = shift ? '0 ' + shift + 'px' : ''
      el.style.setProperty('--guide-length', Math.abs(shift) + 'px')
      el.style.setProperty('--guide-top', shift > 0 ? 'calc(50% - var(--guide-length))' : '50%')
    }
    // Each name tries its usual side (right, or left on the right half of the map), then the other side,
    // and is only shortened when both would run into another name or circle. The chosen property stays on the right.
    const chosen = el.classList.contains('chosen')
    el.classList.remove('compact')  // a hidden name measures 0 wide
    const label = (el.querySelector<HTMLElement>('.caption')?.offsetWidth || 110) + 8
    const box = (west: boolean, dy = 0): Box => {
      const t = y + dy - 14, bt = y + dy + 14
      return west ? { l: x - 18 - label, r: x - 14, t, b: bt } : { l: x + 14, r: x + 18 + label, t, b: bt }
    }
    const free = (b: Box) => b.l >= 0 && b.r <= width && !taken.some(o => o.l < b.r && b.l < o.r && o.t < b.b && b.t < o.b)
    const usual = x > width / 2 && !chosen
    // Usual side, other side, then the same sides nudged a little up or down (crowded south of the peninsula).
    const tries: [boolean, number][] = [[usual, 0], [!usual, 0], [usual, -24], [usual, 24], [!usual, -24], [!usual, 24]]
    const spot = chosen ? [usual, 0] as [boolean, number] : tries.find(([w, dy]) => free(box(w, dy)))
    const [west, dy] = spot ?? [usual, 0]
    el.classList.toggle('west', west)
    el.style.setProperty('--label-dy', dy + 'px')
    const fits = !!spot
    el.classList.toggle('compact', !fits)
    if (x >= 0 && x <= width && y >= 0 && y <= height) {
      occupied.push({ x, y, west })
      taken.push({ l: x - 17, r: x + 17, t: y - 17, b: y + 17 })
      if (fits) taken.push(box(west, dy))
    }
  }
}
function markChosen() {
  for (const [key, marker] of markers) marker.getElement()?.classList.toggle('chosen', key === 'p' + selected.value?.id)
  layoutLabels()
}
function keyboard(marker: Marker, title: string, action: () => void) {
  const el = marker.getElement()
  el?.setAttribute('aria-label', title)
  el?.addEventListener('keydown', event => {
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault()
      action()
    }
  })
}
function propertyMarker(p: Located) {
  // textContent: names typed by managers are never read as markup.
  const body = document.createElement('span')
  body.className = 'beacon'
  body.style.setProperty('--signal', COLOURS[p.status])
  const label = document.createElement('span')
  label.className = 'caption'
  const name = document.createElement('span')
  name.textContent = p.name
  const count = document.createElement('b')
  count.textContent = String(p.open)
  label.append(name, count)
  body.append(label)
  const title = `${p.name} · ${statusTitle(p)} · ${p.open} open tickets`
  const marker = L.marker([p.latitude, p.longitude], {
    icon: L.divIcon({ html: body, className: 'jmb-marker', iconSize: [36, 36] }), title, riseOnHover: true,
  }).addTo(map!).on('click', () => inspect(p))
  keyboard(marker, title, () => inspect(p))
  markers.set('p' + p.id, marker)
}
function stateMarker(g: StateGroup) {
  const at = STATE_AT[g.name]
  if (!at) return
  const body = document.createElement('span')
  body.className = 'state-pin'
  const count = document.createElement('b')
  count.textContent = String(g.properties.length)
  body.append(count)
  if (g.emergency) {
    const alert = document.createElement('i')
    alert.className = 'alert'
    alert.textContent = String(g.emergency)
    body.append(alert)
  }
  const label = document.createElement('span')
  label.className = 'caption'
  const name = document.createElement('span')
  name.textContent = stateLabel(g.name)
  label.append(name)
  body.append(label)
  const title = `${stateLabel(g.name)} · ${g.properties.length} ${g.properties.length === 1 ? 'property' : 'properties'}`
    + (g.emergency ? ` · ${g.emergency} emergency` : '') + '. Zoom in'
  const marker = L.marker(at, {
    icon: L.divIcon({ html: body, className: 'jmb-marker state-marker', iconSize: [40, 40] }), title, riseOnHover: true,
  }).addTo(map!).on('click', () => chooseState(g.name))
  keyboard(marker, title, () => chooseState(g.name))
  markers.set('s' + g.name, marker)
}
function drawMarkers() {
  if (!map) return
  for (const marker of markers.values()) marker.remove()
  markers.clear()
  if (region.value) for (const p of points.value) propertyMarker(p)
  else {
    for (const g of groups.value) stateMarker(g)
    for (const p of stateless.value) propertyMarker(p)
  }
  markChosen()
}

function toggleSize() {
  if (expanded.value) wideMap.value?.close()
  else {
    expanded.value = true
    wideMap.value?.showModal()
  }
}
function shrink() {
  expanded.value = false
  nextTick(() => expandButton.value?.focus({ preventScroll: true }))
}

// Remember the level for this tab, so Back to HQ (or a reload) returns to the same state and property.
interface View { lat: number, lng: number, zoom: number, width: number, height: number }
function remember(withView = false) {
  if (!restored) return
  try {
    let view: View | undefined
    if (withView && map) {
      const { lat, lng } = map.getCenter()
      const { x: width, y: height } = map.getSize()
      view = { lat, lng, zoom: map.getZoom(), width, height }
    }
    sessionStorage.setItem(MEMORY, JSON.stringify({ state: region.value, property: selected.value?.id ?? null, view }))
  } catch { /* Map navigation still works when storage is disabled. */ }
}
function restore() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(MEMORY) ?? 'null') as { state: string | null, property: number | null, view?: View } | null
    if (!saved) return
    if (saved.state && props.properties.some(p => p.state === saved.state)) region.value = saved.state
    const p = props.properties.find(x => x.id === saved.property)
    if (p) {
      region.value = p.state || null
      selected.value = p
    }
    if (region.value === saved.state && (p?.id ?? null) === saved.property) return saved.view
  } catch { /* a broken saved value: start at the Malaysia level */ } finally {
    restored = true
  }
}

async function initialise() {
  try {
    L = await import('leaflet')
    if (!box.value) return
    map = L.map(box.value, {
      zoomControl: false, trackResize: false, scrollWheelZoom: false, minZoom, maxZoom, zoomSnap: .5, attributionControl: true,
    })
    map.attributionControl.setPrefix(false)
    map.on('moveend zoomend', layoutLabels)
    map.setView([4.1, 109.5], 5.5)  // all of Malaysia until the markers are placed
    const view = restore()
    drawMarkers()
    await nextTick()
    if (!map || !box.value) return
    // A different screen size needs new marker padding. Otherwise keep the manager's pan and zoom.
    if (view && view.width === map.getSize().x && view.height === map.getSize().y &&
        [view.lat, view.lng, view.zoom].every(Number.isFinite) && view.zoom >= minZoom && view.zoom <= maxZoom) {
      map.setView([view.lat, view.lng], view.zoom, { animate: false })
    } else showLevel(false)
    remember(true)
    map.on('moveend', () => remember(true))
    layer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map)
    layer.on('tileerror', () => { tilesMissing.value = true })
    layer.on('load', () => {
      tilesMissing.value = !!box.value?.querySelector('.leaflet-tile:not(.leaflet-tile-loaded)')
    })
    let size = map.getSize()
    resize = new ResizeObserver(() => {
      if (!map || !box.value) return
      if (size.x === box.value.clientWidth && size.y === box.value.clientHeight) return
      map.invalidateSize({ pan: false })
      size = map.getSize()
      showLevel(false)
    })
    resize.observe(box.value)
    ready.value = true
  } catch {
    loadingFailed.value = true
  }
}

watch(matches, () => {
  if (selected.value && !matches.value.some(p => p.id === selected.value?.id)) selected.value = null
  // An empty search stays within the chosen state. Never substitute another branch.
  if (region.value && !allStates.value.includes(region.value)) region.value = null
  drawMarkers()
  showLevel()
}, { flush: 'post' })
watch([region, selected], () => {
  emit('region', region.value)
  if (import.meta.client) remember()
}, { immediate: true })
onMounted(initialise)
onBeforeUnmount(() => {
  resize?.disconnect()
  map?.remove()
  map = undefined
  markers.clear()
})
</script>

<template>
  <div class="property-map">
    <dialog ref="wideMap" class="wide-map" aria-label="Expanded property map" @close="shrink" />
    <Teleport :to="wideMap ?? 'body'" :disabled="!expanded">
      <div ref="stage" class="map-stage" @keydown.esc="back">
        <div ref="box" class="map" role="region" aria-label="Map of managed properties by state" />
        <div class="overlay">
          <div ref="tools" class="map-tools">
            <label class="find-property">
              <FlowIcon name="search" />
              <input v-model="search" type="search" aria-label="Search properties" placeholder="Find property" maxlength="80">
            </label>
            <label class="choice">
              <select :value="region ?? ''" aria-label="Map state" @change="chooseState(($event.target as HTMLSelectElement).value || null)">
                <option value="">All states</option>
                <option v-for="name in allStates" :key="name" :value="name">{{ stateLabel(name) }}</option>
              </select>
              <FlowIcon name="down" />
            </label>
            <label class="choice">
              <select v-model="kind" aria-label="Map property type">
                <option value="">All types</option>
                <option v-for="type in types" :key="type" :value="type">{{ kinds[type] ?? type }}</option>
              </select>
              <FlowIcon name="down" />
            </label>
            <label class="choice">
              <select v-model="status" aria-label="Map status">
                <option value="">All statuses</option>
                <option v-for="(text, key) in LABELS" :key="key" :value="key">{{ text }}</option>
              </select>
              <FlowIcon name="down" />
            </label>
            <span class="tool-end">
              <button type="button" class="round locate" aria-label="Reset map: all of Malaysia" title="Reset map (all states)" @click="reset">
                <FlowIcon name="pin" />
              </button>
              <button ref="expandButton" type="button" class="round" :aria-label="expanded ? 'Exit expanded map' : 'Expand map'"
                      :title="expanded ? 'Exit expanded map' : 'Expand map'" @click="toggleSize">
                <FlowIcon :name="expanded ? 'shrink' : 'expand'" />
              </button>
            </span>
          </div>

          <nav v-if="region || selected" class="crumbs" aria-label="Map level">
            <button type="button" @click="chooseState(null)">Malaysia</button>
            <template v-if="region">
              <span aria-hidden="true">›</span>
              <button v-if="selected" type="button" @click="closeDetails">{{ stateLabel(region) }}</button>
              <strong v-else aria-current="location">{{ stateLabel(region) }}</strong>
            </template>
            <template v-if="selected">
              <span aria-hidden="true">›</span>
              <strong aria-current="location">{{ selected.name }}</strong>
            </template>
            <button v-if="!selected" type="button" class="all" @click="chooseState(null)"><FlowIcon name="left" />All states</button>
          </nav>

          <aside v-if="selected" :key="selected.id" class="map-card" aria-label="Property summary">
            <button ref="closeButton" type="button" class="icon-button" aria-label="Close summary" @click="closeDetails"><FlowIcon name="x" /></button>
            <p class="kind"><FlowIcon name="building" />{{ kinds[selected.kind] ?? selected.kind }}</p>
            <h3>{{ selected.name }}</h3>
            <p v-if="!located(selected)" class="condition">Map location missing</p>
            <p v-if="place(selected)" class="condition"><FlowIcon name="pin" />{{ place(selected) }}</p>
            <p v-if="selected.office_closed" class="condition">
              <i :style="{ background: COLOURS.holiday }" />Office closed – {{ selected.holiday_title }}
            </p>
            <p v-else-if="selected.status !== 'inactive'" class="condition">
              <i :style="{ background: COLOURS.ok }" />Office open
            </p>
            <p v-if="selected.status !== 'ok' && selected.status !== 'holiday'" class="condition">
              <i :style="{ background: COLOURS[selected.status] }" />{{ statusTitle(selected) }}
            </p>
            <dl>
              <template v-if="selected.blocks !== undefined"><dt>{{ landed(selected) ? 'Streets' : 'Blocks' }}</dt><dd>{{ selected.blocks }}</dd></template>
              <dt>{{ landed(selected) ? 'Houses' : 'Units' }}</dt><dd>{{ selected.units }}</dd>
              <dt>Open tickets</dt><dd>{{ selected.open }}</dd>
              <dt>Emergency</dt><dd :class="{ red: selected.emergency }">{{ selected.emergency }}</dd>
              <dt>Overdue</dt><dd>{{ selected.overdue }}</dd>
              <template v-if="selected.office_closed"><dt class="reopening">Reopening</dt><dd>{{ day(selected.reopens_on) }}</dd></template>
              <dt>Fees paid</dt><dd>{{ selected.collection_rate == null ? '–' : selected.collection_rate + '%' }}</dd>
            </dl>
            <button type="button" class="open" :disabled="busy" @click="openDashboard(selected.id)">
              Open dashboard <FlowIcon name="forward" />
            </button>
          </aside>
        </div>

        <div v-if="hasPins && !loadingFailed" class="zoom">
          <button type="button" aria-label="Zoom in" :disabled="zoom >= maxZoom" @click="map?.zoomIn()"><FlowIcon name="plus" /></button>
          <button type="button" aria-label="Zoom out" :disabled="zoom <= minZoom" @click="map?.zoomOut()"><FlowIcon name="minus" /></button>
        </div>
        <div v-if="loadingFailed || (!selected && !hasPins)" class="map-notice" role="status">
          <strong v-if="loadingFailed">Map unavailable</strong>
          <strong v-else-if="inRegion.length">No locations for these properties</strong>
          <strong v-else>{{ filtered ? 'No matching properties' : 'No properties yet' }}</strong>
          <button v-if="filtered" type="button" class="secondary" @click="clearFilters">Clear filters</button>
        </div>
        <div v-else-if="tilesMissing && !selected" class="map-warning" role="status">
          Map tiles unavailable
          <button type="button" @click="tilesMissing = false; layer?.redraw()">Retry</button>
        </div>

        <template v-if="!selected && !loadingFailed">
          <section v-if="current" class="state-summary" :aria-label="stateLabel(current.name) + ' summary'">
            <p><strong>{{ stateLabel(current.name) }}</strong> · {{ current.properties.length }} {{ current.properties.length === 1 ? 'property' : 'properties' }}</p>
            <dl>
              <div><dt>Units</dt><dd>{{ current.units }}</dd></div>
              <div><dt>Open</dt><dd>{{ current.open }}</dd></div>
              <div><dt>Emergency</dt><dd :class="{ red: current.emergency }">{{ current.emergency }}</dd></div>
              <div><dt>Offices closed</dt><dd :class="{ blue: current.closed }">{{ current.closed }}</dd></div>
            </dl>
            <div class="legend inline" aria-label="Marker colours">
              <span v-for="(label, key) in LABELS" :key="key"><i :style="{ background: COLOURS[key] }" />{{ label }}</span>
            </div>
          </section>
          <div v-else-if="!region && groups.length" class="legend country" aria-label="Map key">
            <strong>{{ matches.length }} {{ matches.length === 1 ? 'property' : 'properties' }} · {{ groups.length }} {{ groups.length === 1 ? 'state' : 'states' }}</strong>
            <span><i class="amber" />State · number of properties</span>
            <span><i class="red-badge" />Emergency complaints</span>
          </div>
        </template>
      </div>
    </Teleport>

    <ul v-if="inRegion.length" class="places" aria-label="Properties on this map">
      <li v-for="p in inRegion" :key="p.id">
        <button type="button" :disabled="busy || (!ready && !loadingFailed)" :aria-label="(loadingFailed ? 'Open ' : 'Preview ') + p.name" @click="preview(p)">
          <i :style="{ background: COLOURS[p.status] }" />
          <span><strong>{{ p.name }}</strong><small>{{ located(p) ? LABELS[p.status] : 'Location missing' }}{{ p.state ? ' · ' + stateLabel(p.state) : '' }}</small></span>
          <FlowIcon :name="loadingFailed ? 'upRight' : 'pin'" />
        </button>
      </li>
    </ul>
    <p v-if="inRegion.some(p => !located(p))" class="note">
      Some properties have no map location yet. Add it in <NuxtLink to="/properties">Properties</NuxtLink> (they are still counted in their state).
    </p>
  </div>
</template>

<style scoped>
.property-map { min-width: 0; }
.map-stage {
  --pad: 14px; --control: 38px;
  container-type: inline-size; position: relative; isolation: isolate; overflow: hidden;
  background: #f3f4f4; height: clamp(515px, 60vh, 610px); border-radius: 13px;
}
.map { position: absolute; inset: 0; z-index: 0; background: #f4f5f5; font: inherit; }
.map :deep(.leaflet-tile-pane) { filter: grayscale(1) brightness(1.10); opacity: .42; }
.map :deep(.leaflet-control-attribution) { font-size: 13px; background: #fffc; color: #535b59; }
.map :deep(.leaflet-control-attribution a) { color: #375147; }
.wide-map { padding: 0; border: none; width: min(1680px, 96vw); max-height: 95dvh; overflow: hidden; }
.wide-map .map-stage { height: max(480px, 92dvh); }
@media (max-height: 525px) { .wide-map { overflow-y: auto; } }
.wide-map::backdrop { background: #10251f99; }
:global(body:has(.wide-map[open])) { overflow: hidden; }

/* Tools, breadcrumb and the property card stack at the top-left; the card shrinks (and scrolls) to fit. */
.overlay {
  position: absolute; inset: var(--pad) var(--pad) 34px; z-index: 2; display: flex; flex-direction: column; gap: 8px;
  align-items: flex-start; pointer-events: none;
}
.overlay > * { pointer-events: auto; }
.map-tools { pointer-events: none !important; align-self: stretch; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.map-tools > * { pointer-events: auto; flex: none; position: relative; min-width: 0; }
.map-tools .find-property { flex: 1 1 150px; max-width: 220px; }
.tool-end { display: flex; gap: 8px; margin-left: auto; }
.find-property .icon, .choice .icon { position: absolute; inset: 50% auto auto 13px; transform: translateY(-50%); pointer-events: none; width: 16px; color: var(--muted); }
.choice .icon { left: auto; right: 10px; width: 14px; }
.map-tools :is(input,select,.round), .zoom, .legend, .map-notice, .map-warning, .crumbs, .state-summary {
  background: #fffffff5; color: #192724; border: 1px solid #1335250c;
  box-shadow: 0 2px 10px #1f312911; border-radius: 30px;
}
.map-tools :is(input,select,.round) { height: var(--control); min-height: var(--control); font-size: 14px; font-weight: 500; padding: 0 13px; }
.map-tools .find-property input { padding-left: 36px; width: 100%; }
.map-tools .choice select { appearance: none; padding-right: 29px; width: 132px; text-overflow: ellipsis; }
.map-tools :is(input,select):hover { border-color: #91bbaa; }
.map-tools .round { padding: 0; width: var(--control); }
.map-tools .locate { background: #15201d; color: white; }
.round:hover:not(:disabled) { background: var(--accent); color: white; }
.round .icon { width: 17px; }

.crumbs { display: flex; align-items: center; gap: 6px; padding: 4px 6px 4px 12px; font-size: 14px; max-width: 100%; animation: rise .2s ease-out; }
.crumbs button { background: none; color: var(--accent); min-height: 28px; padding: 2px 4px; font-weight: 500; text-decoration: underline; text-underline-offset: 3px; text-decoration-color: #19272455; }
.crumbs button:hover:not(:disabled) { background: var(--soft); color: var(--ink); }
.crumbs span { color: var(--muted); }
.crumbs strong { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.crumbs .all { margin-left: 6px; text-decoration: none; background: var(--tint); border-radius: 20px; padding: 2px 10px 2px 6px; gap: 3px; }
.crumbs .all .icon { width: 15px; }

.zoom { position: absolute; z-index: 2; right: var(--pad); top: 50%; transform: translateY(-50%); display: grid; padding: 2px; }
.zoom button { background: transparent; color: var(--ink); width: 34px; min-height: 34px; padding: 0; border-radius: 50%; }
.zoom button:hover:not(:disabled) { background: var(--tint); }
.zoom::before { position: absolute; content: ''; inset: 50% 10px auto; height: 1px; background: var(--line); }
.legend { position: absolute; z-index: 2; left: var(--pad); bottom: 22px; display: flex; flex-wrap: wrap; row-gap: 3px; column-gap: 13px; max-width: calc(100% - 2 * var(--pad) - 44px); padding: 7px 12px; font-size: 13.5px; }
.legend strong { font-weight: 600; }
.legend span, .condition { display: flex; white-space: nowrap; align-items: center; gap: 5px; }
i { display: inline-block; width: 8px; height: 8px; flex: none; border-radius: 50%; }
i.amber { width: 12px; height: 12px; background: var(--gold); box-shadow: 0 0 0 2px #fff, 0 0 0 3px #c5841466; }
i.red-badge { width: 10px; height: 10px; background: #da403f; border: 2px solid white; box-sizing: content-box; }
.state-summary {
  position: absolute; z-index: 2; left: var(--pad); bottom: 22px; max-width: calc(100% - 2 * var(--pad) - 44px);
  border-radius: 14px; padding: 10px 14px; display: grid; gap: 6px; font-size: 14px; animation: rise .2s ease-out;
}
.state-summary strong { font-weight: 600; }
.state-summary dl { display: flex; flex-wrap: wrap; gap: 4px 18px; margin: 0; }
.state-summary dt { color: var(--muted); font-size: 13px; }
.state-summary dd { margin: 0; font-size: 17px; font-weight: 700; }
.legend.inline { position: static; padding: 6px 0 0; box-shadow: none; border: none; border-top: 1px solid var(--line); border-radius: 0; background: none; max-width: none; font-size: 13px; }
.red { color: var(--red); }
.blue { color: #2f6fd6; }
.map-notice, .map-warning { position: absolute; z-index: 2; top: 50%; left: 50%; transform: translate(-50%,-50%); border-radius: 12px; padding: 15px; text-align: center; font-size: 14px; }
.map-notice button { margin: 10px auto 0; display: block; }
.map-warning { top: auto; bottom: 63px; font-size: 13.5px; padding: 5px 8px; transform: translateX(-50%); white-space: nowrap; }
.map-warning button { min-height: 28px; font-size: 13.5px; padding: 4px 8px; }

/* Property markers: the hotspot sits on the actual coordinate. Charcoal = the property being looked at. */
.map :deep(.beacon) {
  display: grid; place-items: center; position: relative; width: 36px; height: 36px; border-radius: 50%;
  background: color-mix(in srgb, var(--signal) 18%, transparent); box-shadow: 0 0 0 7px color-mix(in srgb, var(--signal) 7%, transparent);
}
.map :deep(.beacon::before) { content: ''; width: 13px; height: 13px; background: var(--signal); border: 2px solid white; border-radius: 50%; box-shadow: 0 1px 5px #172e2440; }
.map :deep(.chosen .beacon) { background: #15201d26; box-shadow: 0 0 0 7px #15201d14; }
.map :deep(.chosen .beacon::before) { width: 17px; height: 17px; background: #15201d; border-width: 3px; }
.map :deep(.chosen) { z-index: 1000 !important; }
/* Its name is already in the summary card, so the chosen marker shows only the charcoal dot. */
.map :deep(.chosen .caption) { display: none !important; }
.map :deep(.caption) {
  position: absolute; left: 100%; top: 50%; transform: translateY(calc(-50% + var(--label-dy, 0px))); display: flex; align-items: center; gap: 7px;
  padding: 4px 4px 4px 11px; border-radius: 20px; background: white; color: #1c2925; font-size: 14px;
  line-height: 1.25; font-weight: 500; box-shadow: 0 2px 10px #10291d21; white-space: nowrap;
}
.map :deep(.caption span) { flex: none; width: max-content; max-width: min(22cqw, 165px); text-overflow: ellipsis; overflow: hidden; }
.map :deep(.caption b) { min-width: 23px; background: #14211c; color: white; border-radius: 18px; text-align: center; padding: 5px; font-size: 13.5px; }
.map :deep(.west .caption) { left: auto; right: 100%; }
.map :deep(.compact:not(:focus,:hover) .caption) { display: none; }
.map :deep(.jmb-marker:is(:focus,:hover) .caption) { background: #15261f; color: white; }
.map :deep(.jmb-marker:is(:focus,:hover) .caption b) { background: var(--tint); color: var(--accent); }

/* State markers (Malaysia level): amber circle with the number of properties, a red badge for emergencies. */
.map :deep(.state-marker::before) {
  content: ''; position: absolute; left: 50%; top: var(--guide-top); height: var(--guide-length, 0);
  border-left: 1px dashed #886006a8; pointer-events: none; z-index: -1;
}
.map :deep(.state-pin) { position: relative; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 50%; background: #ffb32933; cursor: pointer; }
.map :deep(.state-pin > b) {
  display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: var(--gold); color: #15201d;
  font-size: 15px; font-weight: 700; border: 2px solid white; box-shadow: 0 2px 8px #6b4a0040; transition: transform .15s;
}
.map :deep(.state-marker:is(:hover,:focus) .state-pin > b) { transform: scale(1.12); background: #15201d; color: var(--gold); }
.map :deep(.state-pin > .alert) {
  position: absolute; top: -2px; right: -3px; width: auto; height: auto; min-width: 18px; padding: 1px 4px; border-radius: 10px;
  background: #da403f; color: white; font-size: 12px; font-weight: 700; line-height: 1.25; font-style: normal; text-align: center; border: 2px solid white;
}
.map :deep(.state-pin .caption span) { max-width: min(34cqw, 165px); }
.map :deep(.state-pin .caption) { padding: 5px 11px; font-weight: 600; }

.map-card {
  position: relative; width: 300px; max-width: 100%; padding: 15px 16px; min-height: 0; overflow: hidden auto; flex: 0 1 auto;
  scrollbar-width: thin; scrollbar-color: #c9cfd4 transparent;
  border-radius: 14px; background: white; box-shadow: 0 5px 24px #173c2b26; font-size: 14.5px; animation: rise .2s ease-out;
}
.map-card .icon-button { position: absolute; top: 7px; right: 7px; width: 31px; min-height: 31px; }
.map-card h3 { margin: 3px 26px 5px 0; font-size: 18px; }
.map-card .kind { display: flex; align-items: center; gap: 6px; font-weight: 500; color: var(--accent); }
.map-card .kind .icon, .condition .icon { width: 15px; height: 15px; color: var(--muted); flex: none; }
.condition { color: var(--muted); line-height: 1.3; margin-top: 3px; }
/* In the card the lines wrap instead of running off the edge ("Christmas Holic…"). */
.map-card .condition { white-space: normal; align-items: flex-start; overflow-wrap: anywhere; }
.map-card .condition i { margin-top: 6px; }
.map-card .condition .icon { margin-top: 2px; }
.map-card::-webkit-scrollbar { width: 6px; }
.map-card::-webkit-scrollbar-thumb { background: #c9cfd4; border-radius: 6px; }
.map-card::-webkit-scrollbar-track { background: transparent; }
.map-card dl { display: grid; grid-template-columns: 1fr auto 1fr auto; gap: 3px 8px; border-top: 1px solid var(--line); padding-top: 8px; margin: 10px 0; font-size: 13.5px; }
.map-card dt { color: var(--muted); }
.map-card .reopening { grid-column: 1 / 3; }
.map-card .reopening + dd { grid-column: 3 / -1; }
.map-card dd { text-align: right; font-weight: 600; }
.map-card .open { width: 100%; font-size: 14px; min-height: 38px; padding: 7px 9px; }
@keyframes rise { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .map-card, .crumbs, .state-summary { animation: none; } }

.places { list-style: none; padding: 6px 0 0; display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,180px),1fr)); gap: 5px; }
.places button {
  width: 100%; padding: 9px; text-align: left; align-items: center; gap: 9px; justify-content: start;
  background: none; color: var(--ink); font-size: 14px;
}
.places button:hover:not(:disabled) { background: var(--soft); }
.places strong, .places small { display: block; }
.places small { margin-top: 2px; font-size: 13.5px; color: var(--muted); font-weight: 450; }
.places .icon { margin-left: auto; width: 15px; color: var(--accent); }
.note { font-size: 14px; color: var(--muted); padding-top: 4px; }
@container (max-width: 640px) {
  .map-tools .choice select { width: 118px; }
  .legend { gap: 8px; padding: 6px 9px; }
}
@container (max-width: 559px) {
  .map-tools { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 6px; }
  .map-tools .find-property { grid-column: 1 / -1; max-width: none; width: calc(100% - 2 * var(--control) - 16px); }
  .tool-end { position: absolute; right: 0; top: 0; }
  .legend.country span { display: none; }
  .map-card { margin-top: auto; width: 100%; max-height: 57%; padding: 12px; }
  .map-card .open { position: sticky; bottom: 0; }
  .map-tools .choice select { width: 100%; padding-inline: 8px 21px; font-size: 13px; }
  .choice .icon { right: 6px; }
  .legend.inline { display: none; }
  .state-summary { font-size: 13px; padding: 8px 10px; }
  .state-summary dl { display: grid; grid-template-columns: 1fr 1fr; gap: 3px 12px; }
  .crumbs { gap: 2px; font-size: 13px; }
  .crumbs .all { flex: none; margin-left: 2px; font-size: 13px; }
  .overlay:has(.map-card) ~ .zoom { display: none; }
  .map :deep(.caption) { font-size: 13.5px; gap: 4px; padding-left: 8px; }
  .zoom { right: 8px; top: auto; bottom: 24px; transform: none; }
  .map-notice { width: 85%; top: 60%; }
}
@container (max-width: 320px) {
  .map-card dl { grid-template-columns: 1fr auto; gap: 2px 10px; }
  .map-card .reopening, .map-card .reopening + dd { grid-column: auto; }
}
@media (max-width: 625px) {
  .map-stage { --pad: 9px; height: clamp(535px, 72svh, 650px); }
  .places { grid-template-columns: 1fr; }
  .places button { padding-block: 5px; }
}
</style>
