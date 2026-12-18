<script setup lang="ts">
// Admin: the properties the management company looks after (FR-44, improvement guide item 3) – an overview of each,
// adding and editing properties, making their units, and which staff may open each one. Staff never see another
// property's records; the server checks this on every request (backend/app/properties.py).
// FR-46: services per property, the standard facilities of its type, and a property that leaves us: archive (hold),
// resume, download everything (ZIP), then delete permanently by typing its code.
definePageMeta({ roles: ['manager'] }) // FR-45: the management company only

interface Row {
  id: number, code: string, name: string, kind: keyof typeof KINDS, address: string | null
  guardhouse_phone: string | null, office_phone: string | null, office_email: string | null, office_hours: string | null
  latitude?: number | null, longitude?: number | null, state?: string | null, city?: string | null, postcode?: string | null
  active: boolean, archived_at: string | null, exported_at: string | null, units: number, blocks: number, open_tickets: number, escalated: number, staff: number
}
interface StaffAccess { id: number, email: string, allowed: boolean, role: 'staff' | 'admin' }
import { STATES, stateLabel } from '~/utils/malaysia'
const KINDS = { condominium: 'Condominium', serviced_apartment: 'Serviced apartments', apartment: 'Apartments', semi_d: 'Semi-D houses', terrace: 'Terrace houses' }

const api = useApi()
const property = useProperty()
const rows = ref<Row[]>([])
const error = ref('')
const message = ref('')
const busy = ref(false)
const showAdd = ref(false)
const add = reactive({ code: '', name: '', kind: 'condominium', address: '', state: '', city: '', postcode: '',
  latitude: '' as string | number, longitude: '' as string | number })
const open = ref<number | null>(null)
const edit = reactive({ name: '', kind: 'condominium', address: '', active: true,
  guardhouse_phone: '', office_phone: '', office_email: '', office_hours: '', state: '', city: '', postcode: '',
  latitude: '' as string | number, longitude: '' as string | number })
// FR-55: an empty box sends null (no map marker); otherwise the number
const where = (v: string | number) => v === '' || v === null ? null : Number(v)
const units = reactive({ blocks: 'A, B', floors: 10, units_per_floor: 4 })
const staff = ref<StaffAccess[]>([])
const catalogue = ref<Record<string, { code: string, label: string }[]>>({})
const services = ref<Record<string, boolean>>({})
const landed = (r: { kind: string }) => r.kind === 'semi_d' || r.kind === 'terrace' // houses: streets, rows, houses

async function load() {
  try {
    rows.value = await api<Row[]>('/properties')
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e, 'Could not load the properties.')
  }
}
onMounted(load)

async function run(work: () => Promise<unknown>, done: (r: any) => string) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    message.value = done(await work())
    await load()
    await property.load() // the switcher and banner follow
  } catch (e) {
    error.value = errorMessage(e, 'That did not work. Please check and try again.')
  } finally {
    busy.value = false
  }
}
async function openProperty(id: number) {
  busy.value = true
  try {
    await property.select(id, '/')
  } catch (e) {
    busy.value = false
    error.value = errorMessage(e, 'Could not open this property.')
  }
}
const addProperty = () => run(() => api('/properties', { method: 'POST', body: { ...add, address: add.address || null,
  city: add.city || null, postcode: add.postcode || null,
  latitude: where(add.latitude), longitude: where(add.longitude) } }),
  (r: Row) => {
    showAdd.value = false
    Object.assign(add, { code: '', name: '', kind: 'condominium', address: '', state: '', city: '', postcode: '', latitude: '', longitude: '' })
    return `${r.name} added in ${stateLabel(r.state ?? '')} – it is on the HQ map now. Next: make its units and give staff access (Manage).`
  })
async function manage(row: Row) {
  if (open.value === row.id) {
    open.value = null
    return
  }
  open.value = row.id
  Object.assign(edit, { name: row.name, kind: row.kind, address: row.address ?? '', active: row.active,
    guardhouse_phone: row.guardhouse_phone ?? '', office_phone: row.office_phone ?? '',
    office_email: row.office_email ?? '', office_hours: row.office_hours ?? '',
    state: row.state ?? '', city: row.city ?? '', postcode: row.postcode ?? '',
    latitude: row.latitude ?? '', longitude: row.longitude ?? '' })
  staff.value = await api<StaffAccess[]>(`/properties/${row.id}/staff`)
  if (!Object.keys(catalogue.value).length) catalogue.value = (await api<{ groups: typeof catalogue.value }>('/properties/catalogue')).groups
  services.value = await api<Record<string, boolean>>(`/properties/${row.id}/services`)
}
const save = (row: Row) => run(() => api(`/properties/${row.id}`, { method: 'POST', body: { ...edit, address: edit.address || null,
  state: edit.state || undefined, city: edit.city || null, postcode: edit.postcode || null,
  latitude: where(edit.latitude), longitude: where(edit.longitude) } }),
  () => `${edit.name} saved.`)
const makeUnits = (row: Row) => run(() => api(`/properties/${row.id}/units`, { method: 'POST', body: {
  blocks: units.blocks.split(/[\s,]+/).filter(Boolean), floors: units.floors, units_per_floor: units.units_per_floor } }),
(r: { units_made: number, units: number }) => `${r.units_made} new units made (${r.units} in total).`)
async function toggleStaff(row: Row, person: StaffAccess) {
  await run(() => api(`/properties/${row.id}/staff`, { method: 'POST', body: { staff_id: person.id, allowed: !person.allowed } }),
    () => `${person.email} ${person.allowed ? 'can no longer open' : 'can now open'} ${row.name}.`)
  staff.value = await api<StaffAccess[]>(`/properties/${row.id}/staff`)
}
function archive(row: Row) {
  if (!window.confirm(`Archive ${row.name}? Its records are kept, but nobody can switch to it any more.`)) return
  run(() => api(`/properties/${row.id}/archive`, { method: 'POST' }), () => `${row.name} archived.`)
}
const saveServices = (row: Row) => run(() => api(`/properties/${row.id}/services`, { method: 'POST', body: services.value }),
  () => `${row.name}: services saved. Residents only see what is switched on.`)
const addFacilities = (row: Row) => run(() => api(`/properties/${row.id}/facilities/template`, { method: 'POST' }),
  (r: { added: number }) => r.added
    ? `${r.added} standard facilities added to ${row.name} (recommended ones bookable, optional ones switched off – Facility bookings page).`
    : `${row.name} already has every standard facility of its type.`)
const resume = (row: Row) => run(() => api(`/properties/${row.id}/resume`, { method: 'POST' }), () => `${row.name} is back under our management.`)
async function exportAll(row: Row) {
  error.value = ''
  try {
    const file = await api<Blob>(`/properties/${row.id}/export`, { responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = `hunione-${row.code}.zip`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    message.value = `${row.name}: export downloaded. Keep it safe – after a delete it is the only copy.`
    await load()
  } catch (e) {
    error.value = errorMessage(e, 'Could not make the export.')
  }
}
function removeForever(row: Row) {
  const typed = window.prompt(`Delete ${row.name} and ALL its records (tickets, residents, units, fees, bookings, photos)? `
    + `This cannot be undone. Type the property code ${row.code} to confirm.`)
  if (typed === null) return
  run(() => api(`/properties/${row.id}/delete`, { method: 'POST', body: { confirm_code: typed } }),
    (r: { tickets: number, units: number, residents: number }) =>
      `${row.name} deleted: ${r.tickets} tickets, ${r.units} units and ${r.residents} residents removed.`)
}
</script>

<template>
  <section class="properties">
    <div class="page-head">
      <div>
        <h1>Properties</h1>
        <p class="hint">Every property has its own units, tickets, contractors' jobs, fees, bookings and water bills. Staff only see the properties ticked below.</p>
      </div>
      <button type="button" :aria-expanded="showAdd" @click="showAdd = !showAdd"><FlowIcon name="plus" />Add property</button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="ok" role="status">{{ message }}</p>

    <form v-if="showAdd" class="card add-form" @submit.prevent="addProperty">
      <div class="add-fields">
        <label class="field">Code <input v-model="add.code" required minlength="3" maxlength="20" placeholder="ECO-RES" pattern="[A-Za-z0-9-]{3,20}"></label>
        <label class="field">Name <input v-model="add.name" required minlength="3" maxlength="80" placeholder="Eco Residence"></label>
        <label class="field">Type <select v-model="add.kind"><option v-for="(label, key) in KINDS" :key="key" :value="key">{{ label }}</option></select></label>
        <label class="field wide">Address <input v-model="add.address" maxlength="200" placeholder="Jalan Contoh 1"></label>
        <label class="field">State / Federal Territory <span class="need">(required)</span>
          <select v-model="add.state" required>
            <option value="" disabled>Choose…</option>
            <option v-for="st in STATES" :key="st.name" :value="st.name">{{ stateLabel(st.name) }}</option>
          </select>
        </label>
        <label class="field">City <input v-model="add.city" maxlength="80" placeholder="Kajang"></label>
        <label class="field">Postcode <input v-model="add.postcode" inputmode="numeric" pattern="[0-9]{5}" maxlength="5" placeholder="43000" title="5 digits"></label>
        <label class="field">Latitude (map) <input v-model="add.latitude" type="number" step="0.000001" min="-90" max="90" placeholder="e.g. 2.9270"></label>
        <label class="field">Longitude (map) <input v-model="add.longitude" type="number" step="0.000001" min="-180" max="180" placeholder="e.g. 101.8470"></label>
        <button type="submit" :disabled="busy">Save property</button>
      </div>
      <LocationPicker :latitude="add.latitude" :longitude="add.longitude" :state="add.state"
                      @pick="(la, lo) => { add.latitude = la; add.longitude = lo }" />
    </form>

    <div class="paper records">
      <table>
        <thead><tr><th>Property</th><th>Type</th><th>Units</th><th>Open tickets</th><th>Escalated</th><th>Staff</th><th>Status</th><th /></tr></thead>
        <tbody>
          <template v-for="r in rows" :key="r.id">
            <tr :class="{ archived: r.archived_at }">
              <td data-label="Property"><span><strong>{{ r.name }}</strong><br><span class="hint">{{ r.code }}<template v-if="r.city || r.state"> · {{ [r.city, r.state && stateLabel(r.state)].filter(Boolean).join(', ') }}</template><template v-else-if="r.address"> · {{ r.address }}</template><template v-if="!r.state && !r.archived_at"> · <span class="late">State missing</span></template></span></span></td>
              <td data-label="Type">{{ KINDS[r.kind] }}</td>
              <td data-label="Units"><span>{{ r.units }} <span class="hint">({{ r.blocks }} {{ landed(r) ? 'street' : 'block' }}{{ r.blocks === 1 ? '' : 's' }})</span></span></td>
              <td data-label="Open tickets">{{ r.open_tickets }}</td>
              <td data-label="Escalated" :class="{ late: r.escalated }">{{ r.escalated }}</td>
              <td data-label="Staff">{{ r.staff }}</td>
              <td data-label="Status">{{ r.archived_at ? 'Archived' : r.active ? 'Active' : 'Inactive' }}</td>
              <td class="actions">
                <button v-if="!r.archived_at" type="button" class="secondary" @click="manage(r)">{{ open === r.id ? 'Close' : 'Manage' }}</button>
                <button v-if="!r.archived_at && property.state.value.current?.id !== r.id" type="button" class="secondary" @click="openProperty(r.id)" :disabled="busy">Open</button>
                <template v-if="r.archived_at">
                  <button type="button" class="secondary" :disabled="busy" @click="resume(r)">Resume</button>
                  <button type="button" class="secondary" :disabled="busy" @click="exportAll(r)">Download all (ZIP)</button>
                  <button type="button" class="danger" :disabled="busy || !r.exported_at" :title="r.exported_at ? '' : 'Download the ZIP first'" @click="removeForever(r)">Delete</button>
                </template>
              </td>
            </tr>
            <tr v-if="open === r.id" class="manage">
              <td colspan="8">
                <div class="panes">
                  <form class="form" @submit.prevent="save(r)">
                    <h3>Details</h3>
                    <label>Name <input v-model="edit.name" required minlength="3" maxlength="80"></label>
                    <label>Type <select v-model="edit.kind"><option v-for="(label, key) in KINDS" :key="key" :value="key">{{ label }}</option></select></label>
                    <label>Address <input v-model="edit.address" maxlength="200"></label>
                    <label>State / Federal Territory
                      <select v-model="edit.state" :required="!!r.state">
                        <option value="" :disabled="!!r.state">{{ r.state ? 'Choose…' : 'Not set yet' }}</option>
                        <option v-for="st in STATES" :key="st.name" :value="st.name">{{ stateLabel(st.name) }}</option>
                      </select>
                    </label>
                    <label>City <input v-model="edit.city" maxlength="80"></label>
                    <label>Postcode <input v-model="edit.postcode" inputmode="numeric" pattern="[0-9]{5}" maxlength="5" title="5 digits"></label>
                    <label>Latitude (map) <input v-model="edit.latitude" type="number" step="0.000001" min="-90" max="90" placeholder="e.g. 3.1346"></label>
                    <label>Longitude (map) <input v-model="edit.longitude" type="number" step="0.000001" min="-180" max="180" placeholder="e.g. 101.6865"></label>
                    <LocationPicker :latitude="edit.latitude" :longitude="edit.longitude" :state="edit.state"
                                    @pick="(la, lo) => { edit.latitude = la; edit.longitude = lo }" />
                    <label>Guardhouse phone <input v-model="edit.guardhouse_phone" maxlength="30" placeholder="Given in emergencies"></label>
                    <label>Office phone <input v-model="edit.office_phone" maxlength="30"></label>
                    <label>Office email <input v-model="edit.office_email" type="email" maxlength="255"></label>
                    <label>Office hours <input v-model="edit.office_hours" maxlength="120" placeholder="Mon-Fri 9 am - 5 pm"></label>
                    <p class="hint">Residents see these with <code>/contact</code> in Telegram.</p>
                    <label class="check"><input v-model="edit.active" type="checkbox"> Active (managed by us now)</label>
                    <div class="buttons">
                      <button type="submit" :disabled="busy">Save</button>
                      <button type="button" class="secondary" :disabled="busy" @click="archive(r)">Archive (left our management)</button>
                    </div>
                  </form>
                  <form class="form" @submit.prevent="makeUnits(r)">
                    <h3>Make units</h3>
                    <template v-if="landed(r)">
                      <label>Streets (letters) <input v-model="units.blocks" required placeholder="A, B"></label>
                      <label>Rows per street <input v-model.number="units.floors" type="number" min="1" max="80" required></label>
                      <label>Houses per row <input v-model.number="units.units_per_floor" type="number" min="1" max="30" required></label>
                      <p class="hint">Makes A-01-01 (street A, row 1, house 1) … Houses that exist are kept.</p>
                    </template>
                    <template v-else>
                      <label>Blocks <input v-model="units.blocks" required placeholder="A, B"></label>
                      <label>Floors <input v-model.number="units.floors" type="number" min="1" max="80" required></label>
                      <label>Units per floor <input v-model.number="units.units_per_floor" type="number" min="1" max="30" required></label>
                      <p class="hint">Makes A-01-01, A-01-02 … Units that exist are kept.</p>
                    </template>
                    <button type="submit" :disabled="busy">Make units</button>
                  </form>
                  <div class="form">
                    <h3>JMB admins and staff</h3>
                    <p class="hint">The management company always sees every property.</p>
                    <label v-for="s in staff" :key="s.id" class="check">
                      <input type="checkbox" :checked="s.allowed" :disabled="busy" @change="toggleStaff(r, s)"> {{ s.email }}
                      <span class="hint">({{ s.role === 'admin' ? 'JMB admin' : 'staff' }})</span>
                    </label>
                    <p v-if="!staff.length" class="hint">No staff accounts yet (Accounts page).</p>
                  </div>
                  <form class="form services" @submit.prevent="saveServices(r)">
                    <h3>Services</h3>
                    <p class="hint">Starts with the usual services for {{ KINDS[r.kind] }}. Switched off: residents are not offered it.</p>
                    <fieldset v-for="(items, group) in catalogue" :key="group">
                      <legend>{{ group }}</legend>
                      <label v-for="item in items" :key="item.code" class="check">
                        <input v-model="services[item.code]" type="checkbox" :disabled="busy"> {{ item.label }}
                      </label>
                    </fieldset>
                    <div class="buttons">
                      <button type="submit" :disabled="busy">Save services</button>
                      <button type="button" class="secondary" :disabled="busy" @click="addFacilities(r)">Add standard facilities</button>
                    </div>
                  </form>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.properties { display: grid; gap: var(--gap); }
.add-form { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(260px, 1fr); gap: var(--gap); align-items: start; }
.add-fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 170px), 1fr)); gap: 10px; align-items: end; }
.add-fields .wide { grid-column: span 2; }
.add-fields button { align-self: end; }
.need { color: var(--muted); font-size: 13px; }
@container workspace (max-width: 860px) { .add-form { grid-template-columns: minmax(0, 1fr); } .add-fields .wide { grid-column: auto; } }
.field { display: grid; gap: 4px; font-size: 14px; }
.actions { display: flex; gap: 6px; justify-content: end; flex-wrap: wrap; }
.late { color: var(--red); font-weight: 500; }
tr.archived td { color: var(--muted); }
.manage td { background: var(--soft); }
.panes { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--gap); }
.services { grid-column: 1 / -1; grid-template-columns: repeat(auto-fill, minmax(min(100%, 230px), 1fr)); align-items: start; }
.services h3, .services > .hint, .services .buttons { grid-column: 1 / -1; }
fieldset { min-width: 0; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; display: grid; gap: 4px; align-content: start; }
legend { font-weight: 500; font-size: 14px; padding: 0 4px; }
.buttons { display: flex; gap: 8px; flex-wrap: wrap; }
button.danger { background: var(--red); border-color: var(--red); color: #fff; }
.form { display: grid; gap: 8px; align-content: start; }
.form label { display: grid; gap: 4px; }
.check { display: flex !important; align-items: center; gap: 8px; }
@container workspace (max-width: 1000px) { .panes { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 710px) {
  .records .actions { display: flex; justify-content: start; }
  .form, .form label { min-width: 0; }
}
</style>
