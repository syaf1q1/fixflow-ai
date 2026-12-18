// Runs before every page. Pages are closed unless they say `public: true`.
// This only decides what the browser shows: the backend checks the login and role again on every request.

export default defineNuxtRouteMiddleware(async (to) => {
  if (to.meta.public) return

  const { user, loadUser } = useAuth()
  if (user.value === undefined) await loadUser()

  // Keep old welcome bookmarks working after retiring the intro.
  if (to.path === '/welcome' || to.path === '/welcome/') {
    return navigateTo(user.value ? homeFor(user.value.role) : '/login', { replace: true })
  }
  if (!user.value) {
    if (to.fullPath === '/') return navigateTo('/login', { replace: true })
    return navigateTo({ path: '/login', query: { next: to.fullPath } })
  }
  const roles = to.meta.roles
  // FR-45: the management company may open every page a JMB admin may.
  const role = user.value.role === 'manager' && roles?.includes('admin') ? 'admin' : user.value.role
  if (roles && !roles.includes(role)) {
    return navigateTo(homeFor(user.value.role))
  }
  if (user.value.role !== 'manager') return

  // Entering a company page always leaves the selected JMB, including direct URLs,
  // the logo and the browser's Back button. Only explicit selection can enter a JMB.
  const { state, load, clearSelection } = useProperty()
  if (!state.value.loaded) await load()
  if (isManagementPage(to.path)) {
    if (state.value.current) await clearSelection()
  } else if (!state.value.current && !isSharedPage(to.path)) {
    return navigateTo('/portfolio')
  }
})
