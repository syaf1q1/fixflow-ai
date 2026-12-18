// Labels and time helpers shared by the ticket pages. Auto-imported by Nuxt (app/utils).

export type Urgency = 'low' | 'normal' | 'high' | 'emergency'

export interface TicketRow {
  id: number
  language?: 'zh' | 'ta' | null // FR-51: written in Mandarin or Tamil (preview is the English)
  input_kind?: 'text' | 'voice' | 'video' // FR-50/52
  ticket: string
  created_at: string
  closed_at: string | null // set once staff close it (or the approval is rejected)
  due_at: string | null
  overdue: boolean
  urgency: Urgency | null
  type: string | null
  unit: string | null // null: a common-area report logged by staff without a unit
  block: string | null
  location: string | null
  route: string | null
  status: string
  company: string | null
  has_photo: boolean
  source: string
  reports: number // FR-30: residents who reported this same problem (1 = only this ticket)
  feedback: Feedback | null // FR-33: the resident's answer after closing (null = no answer yet)
  reopened: number // FR-33: times a resident said "not fixed" and the ticket opened again
  owner: string | null // FR-37: email of the responsible staff member
  escalated: boolean // FR-37: the managers were told (overdue or by hand)
  preview: string
}

/** One page of a server-side list (backend/app/paging.py). */
export interface Paged<T> { items: T[], total: number, page: number, page_size: number }

/** Rows per page in full lists; board columns show 5. */
export const LIST_SIZES = [10, 25, 50, 100]

export type Feedback = 'fixed' | 'not_fixed'

export const FEEDBACK_LABELS: Record<Feedback, string> = {
  fixed: '👍 Resident: fixed',
  not_fixed: '👎 Resident: not fixed',
}

export interface Summary {
  open: number
  fixed_30d: number // FR-33: "is it fixed?" answers in the last 30 days
  answered_30d: number
  emergency: number
  waiting_approval: number
  overdue: number
  auto_replied_today: number
}

export const STATUS_LABELS: Record<string, string> = {
  new: 'New',
  not_sorted: 'Not sorted (AI failed)',
  auto_replied: 'Auto-replied',
  open: 'Open',
  waiting_approval: 'Waiting approval',
  approved: 'Approved',
  rejected: 'Rejected',
  assigned: 'Contractor assigned',
  in_progress: 'In progress',
  done: 'Work done',
  closed: 'Closed',
  linked: 'Joined to another ticket',
}

export const JOB_LABELS: Record<string, string> = {
  assigned: 'New – waiting for the contractor',
  accepted: 'Accepted',
  in_progress: 'Work in progress',
  done: 'Done – waiting for staff check',
  verified: 'Checked and closed',
  cancelled: 'Cancelled – ticket closed before the work was done',
}

export const ROUTE_LABELS: Record<string, string> = {
  auto_reply: 'Auto-reply',
  staff: 'Staff',
  approval: 'Approval',
}

/** How the complaint reached the office. Anything but Telegram was typed in by staff (no bot messages). */
export const SOURCE_LABELS: Record<string, string> = {
  telegram: 'Telegram',
  phone: 'Phone call (logged by staff)',
  walk_in: 'At the counter (logged by staff)',
  guardhouse: 'From the guardhouse (logged by staff)',
  schedule: 'Scheduled maintenance (FR-39)',
}

export const LOCATION_LABELS: Record<string, string> = {
  common_area: 'Common area',
  own_unit: 'Own unit',
  unknown: 'Not clear',
}

/** Route reasons from backend/app/ai/routing.py in plain words for staff. */
const REASONS: Record<string, string> = {
  ai_not_sorted: 'The AI could not sort it: a person must read it',
  logged_by_staff: 'Logged by staff: no Telegram chat to auto-reply to, so read the rule answer to the person',
  workflow_error: 'The AI workflow had an error',
  emergency: 'Emergency',
  permission_request: 'Asks for permission or an exception',
  unknown_ai_route: 'The AI gave an unknown route',
  'needs_decision:money': 'Money (refund, compensation, deposit): the JMB decides',
  'needs_decision:legal': 'Legal words (lawyer, court): the JMB decides',
  'auto_reply_blocked:no_rule_to_quote': 'No house rule answers it',
  'auto_reply_blocked:not_a_policy_case': 'Not a rule question or own-unit fault',
  'auto_reply_blocked:no_draft': 'The AI could not write a reply',
  'auto_reply_blocked:own_unit_needs_owner_rule': 'Own-unit problem, but not covered by Rule 7.1',
  'auto_reply_blocked:urgency_high': 'Urgency is high',
  'auto_reply_blocked:urgency_emergency': 'Emergency',
  'auto_reply_blocked:needs_inspection:ceiling_leak': 'Ceiling leak: needs an inspection first',
  'auto_reply_blocked:needs_inspection:from_above': 'May come from the unit above: inspect first',
  'auto_reply_blocked:needs_inspection:seepage': 'Seepage: needs an inspection first',
  'auto_reply_blocked:needs_inspection:wall_crack': 'Wall crack: needs an inspection first',
}

export function reasonLabel(reason: string): string {
  return REASONS[reason] ?? reason
}

const MINUTE = 60_000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

function span(ms: number): string {
  if (ms < HOUR) return `${Math.max(1, Math.round(ms / MINUTE))} min`
  if (ms < DAY) return `${Math.round(ms / HOUR)} h`
  return `${Math.round(ms / DAY)} d`
}

/** "12 min", "3 h", "2 d" since the ticket was made. */
export function ageText(createdAt: string, now: number = Date.now()): string {
  return span(now - new Date(createdAt).getTime())
}

/** Time left before the due time, "OVERDUE", or "–" for finished tickets. */
export function dueText(dueAt: string | null, overdue: boolean, now: number = Date.now()): string {
  if (overdue) return 'OVERDUE'
  if (!dueAt) return '–'
  return span(new Date(dueAt).getTime() - now)
}

/** Malaysia time, e.g. "14 Dec 2026, 3:05 pm". */
export function malaysiaTime(value: string | null): string {
  if (!value) return '–'
  return new Date(value).toLocaleString('en-MY', {
    timeZone: 'Asia/Kuala_Lumpur', day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
  })
}

// FR-51: languages staff do not read are shown in English; the chip says what the resident wrote in.
export const LANGUAGE_LABELS: Record<string, string> = { zh: '中文 Mandarin', ta: 'தமிழ் Tamil' }
export const INPUT_LABELS: Record<string, string> = { voice: '🎤 Voice note', video: '🎥 Video' }
