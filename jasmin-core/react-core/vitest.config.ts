import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "path";

// Separate from vite.config.js so tests don't pick up its dev proxy or its
// ``process.env`` define.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
      "@app": path.resolve(import.meta.dirname, "./src/app"),
      "@shared": path.resolve(import.meta.dirname, "./src/shared"),
      "@features": path.resolve(import.meta.dirname, "./src/features"),
      "@hooks": path.resolve(import.meta.dirname, "./src/shared/hooks"),
      "@routing": path.resolve(import.meta.dirname, "./src/app/routing"),
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    // Keep node_modules and build artefacts out.
    exclude: ["node_modules", "dist", ".vite"],
    // Child processes: the threads pool segfaults once the suite is this
    // large (exit 139, no summary).
    pool: "forks",
    // A worker that crashes mid-suite can leave orphaned forks behind,
    // each burning CPU and memory until killed. Two layers of defence
    // below, plus the pkill prefix of the ``test*`` scripts in
    // ``package.json`` so a freshly started run always starts from a clean
    // slate.
    //
    // Cap concurrent worker processes. The forks pool otherwise spawns ~one
    // fork per CPU core. The danger isn't steady-state — it's the failure
    // mode: when a worker crashes mid-suite (e.g. an MSW
    // ``onUnhandledRequest:'error'`` rejection settling during teardown →
    // "Channel closed" / ERR_IPC_CHANNEL_CLOSED), forks can orphan and pile
    // up, and with no cap the pileup can take the whole machine down.
    // Bounding live forks bounds the blast radius so a single crash can't
    // exhaust a 16 GB Mac.
    maxWorkers: 4,
    // 2 GB per worker. A test that genuinely needs more will fail loudly
    // with ``JavaScript heap out of memory`` — easier to diagnose than a
    // generic "Channel closed" worker crash, and bounded so OS swap doesn't
    // thrash and starve the parent / VS Code.
    execArgv: ["--max-old-space-size=2048"],
    // ``npm run test:coverage``; report-only, without thresholds. Every
    // source file counts, so a module no test loads shows up at 0 %.
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/shared/api/generated/**", "src/test/**", "**/*.d.ts"],
      reporter: ["text-summary", "html", "json-summary"],
    },
    // Per-test budget. Anything legitimately slower than this
    // (build-time integration, large MSW chain) should be marked
    // ``.slow`` and excluded from the default run; everything else
    // failing this is almost certainly a hang.
    testTimeout: 30_000,
    hookTimeout: 30_000,
  },
});
