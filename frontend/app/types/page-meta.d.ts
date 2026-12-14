import type { Role } from '../composables/useAuth'

declare module '#app' {
  interface PageMeta {
    /** Open without logging in (login and email-link pages). */
    public?: boolean
    /** Roles that may open the page. Others are sent to their own first page. */
    roles?: Role[]
  }
}

export {}
