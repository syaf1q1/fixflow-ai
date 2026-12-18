// FR-58: Malaysia's 13 states and 3 federal territories (the server and database keep the same list).
// `at` is where the state's numbered marker sits on the HQ map (roughly the middle of the state).
export const STATES: { name: string, at: [number, number] }[] = [
  { name: 'Johor', at: [2.0, 103.3] },
  { name: 'Kedah', at: [6.05, 100.65] },
  { name: 'Kelantan', at: [5.3, 102.0] },
  { name: 'Melaka', at: [2.3, 102.3] },
  { name: 'Negeri Sembilan', at: [2.8, 102.2] },
  { name: 'Pahang', at: [3.75, 102.6] },
  { name: 'Perak', at: [4.6, 101.05] },
  { name: 'Perlis', at: [6.5, 100.2] },
  { name: 'Pulau Pinang', at: [5.35, 100.35] },
  { name: 'Sabah', at: [5.4, 117.0] },
  { name: 'Sarawak', at: [2.5, 113.0] },
  { name: 'Selangor', at: [3.4, 101.4] },
  { name: 'Terengganu', at: [4.9, 103.0] },
  { name: 'Kuala Lumpur', at: [3.14, 101.69] },
  { name: 'Labuan', at: [5.3, 115.22] },
  { name: 'Putrajaya', at: [2.93, 101.69] },
]
export const STATE_AT: Record<string, [number, number]> = Object.fromEntries(STATES.map(s => [s.name, s.at]))
// Federal territories are labelled as such in forms.
export const TERRITORIES = new Set(['Kuala Lumpur', 'Labuan', 'Putrajaya'])
export const stateLabel = (name: string) => TERRITORIES.has(name) ? `WP ${name}` : name
