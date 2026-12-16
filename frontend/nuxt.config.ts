// In local development, keep the login cookie on the same origin and connect to
// the Python server on IPv4. On Windows, localhost:8000 may also reach Docker on IPv6.
const localApi = process.env.NODE_ENV === 'development' && !process.env.NUXT_PUBLIC_API_BASE

export default defineNuxtConfig({
  compatibilityDate: '2026-11-01',
  devtools: { enabled: false },
  ssr: false,
  routeRules: localApi ? { '/api/**': { proxy: 'http://127.0.0.1:8000/**' } } : {},
  runtimeConfig: {
    public: {
      apiBase: localApi ? '/api' : 'http://localhost:8000', // overridden by NUXT_PUBLIC_API_BASE
    },
  },
  app: {
    head: {
      htmlAttrs: { lang: 'en' },
      title: 'FixFlow AI · Residensi',
      link: [{ rel: 'icon', type: 'image/svg+xml', href: '/favicon.svg' }], // the FixFlow logo (public/favicon.svg)
    },
  },
  typescript: { strict: true },
})
