import { defineConfig, mergeConfig } from 'vite'
import baseConfig from './vite.config.js'

// Writes /build.json with this build's id (VITE_BUILD_ID, set by the Docker
// build), which running apps compare with their own to offer a reload.
const buildIdFile = () => ({
  name: 'build-id-file',
  generateBundle() {
    this.emitFile({
      type: 'asset',
      fileName: 'build.json',
      source: JSON.stringify({ build_id: process.env.VITE_BUILD_ID ?? '' }),
    })
  },
})

// The named chunks. A group takes the modules its ``test`` matches and,
// recursively, their dependencies (Rolldown's
// ``includeDependenciesRecursively``, on by default), except those a group of
// higher ``priority`` has already taken: React stays in vendor-react although
// Ant Design and @react-pdf import it. A module no group takes is left to
// Rolldown's automatic splitting, which gives the modules shared by the boot
// code and the lazy pages chunks of their own, all preloaded at boot. A group
// with ``tags: ['$initial']`` would fold them into the entry, but Rolldown tags
// a module initial before tree-shaking, so through antd's barrel it would pull
// components only lazy pages use (Collapse, Input) onto the boot path.
const chunkGroups = [
  // Matches ``react`` + ``react-dom`` but NOT ``react-router``,
  // ``react-i18next``, ``react-pdf``, etc.
  {
    name: 'vendor-react',
    test: /node_modules\/(react|react-dom)\//,
    priority: 6,
  },
  { name: 'vendor-router', test: /node_modules\/react-router/, priority: 5 },
  {
    name: 'vendor-api',
    test: /node_modules\/(axios\/|@tanstack\/react-query)/,
    priority: 4,
  },
  // ~450 kB gzip, and only about a fifth of it is @react-pdf itself: the bulk
  // is fontkit, pdfkit and yoga-layout's wasm, which it pulls in. Naming the
  // chunk keeps that whole stack behind the lazy PDF routes instead of
  // duplicating it across every page chunk that touches a PDF.
  { name: 'vendor-pdf', test: /node_modules\/@react-pdf\//, priority: 3 },
  // Ant Design's core gets a chunk of its own, so it stays cached across
  // releases: the config provider, which the app root renders, and what it
  // pulls in (the CSS-in-JS runtime, the theme, rc-util). Its components are
  // left to the automatic splitting, which puts each with what uses it: the
  // shell's on the boot path, the rest with the lazy pages (one shared chunk
  // where several use it), so the date picker, tables and trees don't load at
  // boot.
  {
    name: 'vendor-antd',
    test: /\/node_modules\/antd\/es\/config-provider\/index\.js$/,
    priority: 2,
  },
  // One chunk per language, named explicitly: an un-named dynamic import is
  // named after its module's basename, and every locale barrel is
  // ``locales/<lng>/index.ts``, so they would all collide on ``index``. Only
  // ``de`` is statically reachable, so only ``locale-de`` reaches the boot
  // path.
  {
    name: (id) =>
      `locale-${id.match(/\/shared\/i18n\/locales\/([a-z]{2})\//)[1]}`,
    debugName: 'locale-<lng>',
    test: /\/shared\/i18n\/locales\/[a-z]{2}\//,
    priority: 1,
  },
]

// The production build (`npm run build`): the dev config's plugins, defines
// and aliases, plus the build settings.
export default mergeConfig(
  baseConfig,
  defineConfig({
    plugins: [buildIdFile()],
    build: {
      minify: 'terser',
      terserOptions: {
        compress: {
          drop_console: true,
          drop_debugger: true,
        },
        mangle: {
          safari10: true,
        },
      },
      rolldownOptions: {
        output: {
          codeSplitting: { groups: chunkGroups },
          chunkFileNames: 'assets/js/[name]-[hash].js',
          entryFileNames: 'assets/js/[name]-[hash].js',
          assetFileNames: 'assets/[ext]/[name]-[hash].[ext]',
        },
      },
      // The PDF stack's lazy chunk is well over Vite's default warning size.
      chunkSizeWarningLimit: 1800,
    },
  }),
)
