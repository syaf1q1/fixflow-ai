// One browser keeps one login cookie for all its tabs. If someone logs in as another user (or logs out) in a
// different tab, an older tab still shows the first user's page while the server now sees the new user, so its
// buttons fail with "You do not have access". When a tab comes back into view, check who is logged in now and,
// if it changed, reload that tab on the right page for the new user (or the login page).
export default defineNuxtPlugin(() => {
  const { user } = useAuth()
  const api = useApi()
  let checking = false

  async function check() {
    if (checking || document.visibilityState !== 'visible' || user.value === undefined) return
    checking = true
    try {
      let now: SessionUser | null
      try {
        now = await api<SessionUser>('/auth/me')
      } catch (e) {
        if ((e as { status?: number })?.status !== 401) return // server down or no internet: leave the tab alone
        now = null
      }
      const before = user.value
      if ((before?.id ?? null) === (now?.id ?? null)) return
      // A full reload clears everything the old user's page had loaded.
      window.location.assign(now ? homeFor(now.role) : '/login')
    } finally {
      checking = false
    }
  }

  document.addEventListener('visibilitychange', check)
  window.addEventListener('focus', check)
})
