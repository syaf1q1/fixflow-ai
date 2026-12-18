// FR-57: notification categories, shared by the bell, the Notifications page and the HQ dashboard.
export type NoticeCategory = 'emergency' | 'escalated' | 'holiday' | 'reopened' | 'announcement'
export interface Notice {
  id: number, property_id: number | null, property: string | null, category: NoticeCategory, urgent: boolean
  title: string, body: string, link: string | null, created_at: string, read: boolean
}
// The same colours as the property map: red emergency, amber needs attention, blue office closed, green open again.
export const CATEGORY: Record<NoticeCategory, { label: string, colour: string }> = {
  emergency: { label: 'Emergency ticket', colour: '#da403f' },
  escalated: { label: 'Escalated ticket', colour: '#eda300' },
  holiday: { label: 'Office holiday', colour: '#2f6fd6' },
  reopened: { label: 'Office reopened', colour: '#008556' },
  announcement: { label: 'Announcement', colour: '#85908e' },
}

export function relative(iso: string): string {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  return new Date(iso).toLocaleString('en-MY', { dateStyle: 'medium', timeStyle: 'short' })
}
