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
      title: 'HuniOne',
      link: [{ rel: 'icon', type: 'image/svg+xml', href: '/favicon.svg?v=amber' }], // the HuniOne logo (public/favicon.svg)
    },
  },
  typescript: { strict: true },
  vite: {
    // The bundler's "plugins took most of the build time" note is about Vue compiling the pages: normal, not a fault.
    build: { rolldownOptions: { checks: { pluginTimings: false } } },
    plugins: [{
      // Nuxt 4.7 still passes Vite's old css.devSourcemap option, so every build warned "deprecated". Move it to the
      // new name (dev.sourcemap.css) before Vite reads it. Remove this when Nuxt stops sending the old option.
      name: 'hunione-css-sourcemap-option',
      enforce: 'pre',
      config(config: { css?: { devSourcemap?: boolean }, dev?: { sourcemap?: Record<string, unknown> } }) {
        if (config.css && 'devSourcemap' in config.css) {
          const css = config.css.devSourcemap
          delete config.css.devSourcemap
          config.dev = { ...config.dev, sourcemap: { ...config.dev?.sourcemap, css } }
        }
      },
    }],
  },
})
