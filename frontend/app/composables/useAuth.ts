// Login state for the staff website. The login itself is an httpOnly cookie set by the backend,
// so page scripts never see the token (not stored in localStorage).

export type Role = 'staff' | 'contractor' | 'admin' | 'manager' // manager = the management company (FR-45)

export interface SessionUser {
  id: number
  email: string
  role: Role
  company_id: number | null
}

/** $fetch that talks to the FastAPI backend and sends the login cookie. */
export function useApi() {
  const baseURL = useRuntimeConfig().public.apiBase as string
  return $fetch.create({ baseURL, credentials: 'include' })
}

/** The first page for each role after login. */
export function homeFor(role: Role): string {
  if (role === 'contractor') return '/jobs'
  return role === 'manager' ? '/portfolio' : '/'
}

/** The backend's message ("Wrong email or password.") or a fallback for anything else. */
export function errorMessage(error: unknown, fallback: string): string {
  const detail = (error as { data?: { detail?: unknown } })?.data?.detail
  return typeof detail === 'string' ? detail : fallback
}

export function useAuth() {
  // undefined = not checked yet, null = not logged in
  const user = useState<SessionUser | null | undefined>('user', () => undefined)
  const api = useApi()

  async function loadUser(): Promise<void> {
    try {
      user.value = await api<SessionUser>('/auth/me')
    } catch {
      user.value = null
    }
  }

  async function login(email: string, password: string): Promise<SessionUser> {
    const result = await api<SessionUser>('/auth/login', { method: 'POST', body: { email, password } })
    user.value = result
    return result
  }

  async function logout(): Promise<void> {
    await api('/auth/logout', { method: 'POST' }).catch(() => undefined)
    user.value = null
    await navigateTo('/login')
  }

  return { user, loadUser, login, logout }
}
