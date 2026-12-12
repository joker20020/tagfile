import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [vue()],
  build: {
    outDir: `../src-serpens/${mode === 'isolation' ? 'isolation' : 'brownfield'}`,
    emptyOutDir: true,
    rollupOptions: { external: ['https://sdk.serpens.invalid/bridge.js'] },
  },
}))
