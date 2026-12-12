// Staff and contractor website. Rendered in the browser (ssr: false): every page is behind login.
// Tailwind CSS: add it on Day 4 the same way as in your earlier Nuxt project.
export default defineNuxtConfig({
  compatibilityDate: '2026-11-01',
  devtools: { enabled: false },
  ssr: false,
  runtimeConfig: {
    public: {
      apiBase: 'http://localhost:8000', // overridden by NUXT_PUBLIC_API_BASE
    },
  },
  app: {
    head: {
      htmlAttrs: { lang: 'en' },
      title: 'FixFlow AI – Staff',
    },
  },
  typescript: { strict: true },
})
