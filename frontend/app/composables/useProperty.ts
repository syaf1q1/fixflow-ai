// FR-44: the property the staff website is working on. The server keeps the choice in a cookie and checks it on every
// request; this only shows it (banner, switcher) and asks the server to change it.
export interface PropertyInfo {
  id: number
  code: string
  name: string
  kind: 'condominium' | 'serviced_apartment' | 'apartment' | 'semi_d' | 'terrace'
  address: string | null
  active: boolean
  archived_at: string | null
  units: number
  blocks: number
}

type PropertyState = { current: PropertyInfo | null, properties: PropertyInfo[], loaded?: boolean }
const propertyState = () => useState<PropertyState>('property', () => ({ current: null, properties: [] }))

// The three seeded properties use consecutive block or street letters starting at A.
export function usePropertyAreas() {
  const state = propertyState()
  const areaLabel = computed(() => ['semi_d', 'terrace'].includes(state.value.current?.kind ?? '') ? 'Street' : 'Block')
  const areaCodes = computed(() => Array.from('ABCDEFGHIJKLMNOPQRSTUVWXYZ'.slice(0, state.value.current?.blocks ?? 2)))
  return { areaLabel, areaCodes }
}

export function isManagementPage(path: string) {
  return ['/portfolio', '/properties', '/contractors', '/users', '/audit'].includes(path.replace(/\/$/, ''))
}

// FR-56/57: pages HQ can use on the all-properties overview (every property) AND inside one property (that property).
export function isSharedPage(path: string) {
  return ['/holidays', '/notifications'].includes(path.replace(/\/$/, ''))
}

export function useProperty() {
  const state = propertyState()
  const api = useApi()
  const { user } = useAuth()

  async function load() {
    const account = user.value
    try {
      const result = await api<PropertyState>('/properties/mine')
      if (user.value === account) state.value = { ...result, loaded: true }
    } catch {
      if (user.value === account) state.value = { current: null, properties: [], loaded: true } // contractors, or a staff account without a property yet
    }
  }

  // Every page reads the selected property, so the simplest correct way to switch is to reload the page.
  async function select(id: number, destination?: '/') {
    await api('/properties/select', { method: 'POST', body: { property_id: id } })
    if (destination) window.location.assign(destination)
    else window.location.reload()
  }

  // FR-55: the management company leaves the property it opened and goes back to the all-properties overview.
  async function clearSelection() {
    await api('/properties/clear', { method: 'POST' })
    state.value.current = null
  }

  return { state, load, select, clearSelection }
}
