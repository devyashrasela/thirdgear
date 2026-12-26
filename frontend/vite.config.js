import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwind()],
  // macOS may resolve an incompatible native fsevents module from a parent directory.
  server: {
    watch: process.platform === 'darwin' ? { usePolling: true, interval: 300 } : undefined,
  },
})
