import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  base: './',
  plugins: [vue()],
  // Only the Vue entry is a Vite application. Serpens stages other HTML copies
  // beside the Python environment while the dev server is running.
  optimizeDeps: { entries: ['index.html'] },
  server: {
    watch: { ignored: ['**/.artifacts/**', '**/.python/**', '**/.uv-cache/**', '**/src-serpens/**'] },
  },
})
