import { defineConfig, searchForWorkspaceRoot } from 'vite';
import react from '@vitejs/plugin-react';

const apiPort = process.env.PARLEY_API_PORT || '8780';

// `--mode mobile` builds the phone app: the back end runs in the page
// (src/local), SQLite in a worker, output in dist-mobile for Capacitor.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  worker: { format: 'es' },
  define: mode === 'mobile' ? { 'import.meta.env.VITE_PARLEY_LOCAL': JSON.stringify('1') } : {},
  server: {
    host: '127.0.0.1',
    port: Number(process.env.PARLEY_WEB_PORT || 5173),
    strictPort: true,
    fs: { allow: [searchForWorkspaceRoot(process.cwd())] },
    proxy: {
      '/api': {
        target: process.env.PARLEY_API_URL || `http://127.0.0.1:${apiPort}`,
        changeOrigin: false,
      },
    },
  },
  optimizeDeps: {
    exclude: ['@parley/ui', '@parley/theme', '@parley/local-api', '@sqlite.org/sqlite-wasm'],
  },
  build: {
    outDir: mode === 'mobile' ? 'dist-mobile' : 'dist',
    target: mode === 'mobile' ? ['chrome111', 'safari16.4'] : 'modules',
    emptyOutDir: true,
    sourcemap: !!process.env.PARLEY_DEBUG,
    rollupOptions: {
      output: {
        entryFileNames: 'app.js',
        chunkFileNames: 'assets/[name]-[hash].js',
        manualChunks(id) {
          if (!id.includes('node_modules')) return;
          if (id.includes('/react/') || id.includes('/react-dom/') || id.includes('/scheduler/')) return 'vendor-react';
          if (id.includes('/motion/') || id.includes('/framer-motion/')) return 'vendor-motion';
          if (id.includes('/react-icons/')) return 'vendor-icons';
          if (id.includes('/echarts/') || id.includes('/zrender/')) return 'vendor-echarts';
          if (id.includes('/@radix-ui/') || id.includes('/cmdk/') || id.includes('/vaul/') || id.includes('/sonner/')) return 'vendor-ui';
          return 'vendor';
        },
        assetFileNames: info => {
          const name = info.names?.[0] || info.name || '';
          if (name.endsWith('.css')) return 'app.css';
          if (/\.woff2?$/.test(name)) return 'fonts/[name]-[hash][extname]';
          return 'assets/[name]-[hash][extname]';
        },
      },
    },
    chunkSizeWarningLimit: 700,
  },
}));
