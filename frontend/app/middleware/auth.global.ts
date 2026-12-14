// Runs before every page. Pages are closed unless they say `public: true`.
// This only decides what the browser shows: the backend checks the login and role again on every request.
export default defineNuxtRouteMiddleware(async (to) => {
  if (to.meta.public) return

  const { user, loadUser } = useAuth()
  if (user.value === undefined) await loadUser()

  if (!user.value) {
    return navigateTo({ path: '/login', query: to.fullPath === '/' ? {} : { next: to.fullPath } })
  }
  const roles = to.meta.roles
  if (roles && !roles.includes(user.value.role)) {
    return navigateTo(homeFor(user.value.role))
  }
})
