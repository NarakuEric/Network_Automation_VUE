import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const buildMeta = require('../build-meta.cjs').getBuildMeta();
const rootDir = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  define: { __NAOP_BUILD_META__: JSON.stringify(buildMeta) },
  root: rootDir,
  base: './',
  plugins: [vue()],
  css: {
    preprocessorOptions: {
      scss: {
        additionalData: '@use "@/styles/variables" as *;\n',
      },
    },
  },
  resolve: {
    alias: { '@': path.resolve(rootDir, 'src') },
    extensions: ['.ts', '.vue', '.js', '.json'],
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
