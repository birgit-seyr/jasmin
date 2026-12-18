import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [
    react(),
  ],
  define: {
    global: 'globalThis',
    'process.env': {},
  },
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
      // New domain-first layout:
      '@app': path.resolve(import.meta.dirname, './src/app'),
      '@shared': path.resolve(import.meta.dirname, './src/shared'),
      '@features': path.resolve(import.meta.dirname, './src/features'),
      '@hooks': path.resolve(import.meta.dirname, './src/shared/hooks'),
      '@routing': path.resolve(import.meta.dirname, './src/app/routing'),
      buffer: 'buffer/',
    }
  },
  server: {
    port: 3000,
    host: true,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        secure: false,
        ws: true,
        configure: (proxy, options) => {
          proxy.on('proxyReq', (proxyReq, req, res) => {
            const host = req.headers.host || 'localhost:3000';
            const parts = host.split('.');
            
            // Check if we have a subdomain (e.g., solawi.localhost:3000)
            if (parts.length >= 2 && parts[0] !== 'localhost') {
              const subdomain = parts[0];
              const backendHost = `${subdomain}.localhost:8000`;
              
              // Update the host header to point to correct backend
              proxyReq.setHeader('host', backendHost);
              
              console.log(`🔄 [Proxy] ${host} → ${backendHost}${req.url}`);
            } else {
              // Default to localhost:8000
              proxyReq.setHeader('host', 'localhost:8000');
            }
          });
          
          proxy.on('error', (err, req, res) => {
            console.error('❌ Proxy error:', err.message);
          });
        },
      },
      '/media': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        secure: false,
        configure: (proxy, options) => {
          proxy.on('proxyReq', (proxyReq, req, res) => {
            const host = req.headers.host || 'localhost:3000';
            const parts = host.split('.');
            if (parts.length >= 2 && parts[0] !== 'localhost') {
              const subdomain = parts[0];
              proxyReq.setHeader('host', `${subdomain}.localhost:8000`);
            }
          });
        },
      },
      '/static': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        secure: false,
        configure: (proxy, options) => {
          proxy.on('proxyReq', (proxyReq, req, res) => {
            const host = req.headers.host || 'localhost:3000';
            const parts = host.split('.');
            if (parts.length >= 2 && parts[0] !== 'localhost') {
              const subdomain = parts[0];
              proxyReq.setHeader('host', `${subdomain}.localhost:8000`);
            }
          });
        },
      },
    },
  },
})