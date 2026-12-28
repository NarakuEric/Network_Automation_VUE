import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const buildMeta = require('../build-meta.cjs').getBuildMeta();

export default defineConfig({
  define: { __NAOP_BUILD_META__: JSON.stringify(buildMeta) },
  root: __dirname,
  base: './',
  plugins: [vue()],
  resolve: {
    alias: { '@': path.resolve(__dirname, 'src') },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:18765',
      '/media': 'http://127.0.0.1:18765',
      '/ws': { target: 'ws://127.0.0.1:18765', ws: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1600,
  },
});
