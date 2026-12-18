import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import { vendorChunks } from './vite.chunks'

export default defineConfig({
  plugins: [react()],
  base: '/admin/',
  build: {
    outDir: '../testbench_ai_service/static/admin',
    emptyOutDir: true,
    // Monaco already lazy-loads into its own ~3.4 MB chunk; it can't be
    // split further, so the limit is raised to cover it
    chunkSizeWarningLimit: 3500,
    rollupOptions: {
      output: {
        manualChunks: vendorChunks,
      },
    },
  },
  server: {
    // `npm run dev` talks to a locally running service
    proxy: { '/admin/api': 'http://127.0.0.1:8010' },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./vitest.setup.ts'],
    // The slowest editor tests take about 3 s on their own; under load (a CI runner, or many
    // workers on one machine) the 5 s default made them time out at random.
    testTimeout: 15000,
  },
})
