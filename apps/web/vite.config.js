import { defineConfig, searchForWorkspaceRoot } from 'vite';
import react from '@vitejs/plugin-react';

const apiPort = process.env.PARLEY_API_PORT || '8780';

export default defineConfig({
  plugins: [react()],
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
    exclude: ['@parley/ui', '@parley/theme'],
  },
  build: {
    outDir: 'dist',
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
});
