import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const repoRoot = fileURLToPath(new URL('.', import.meta.url));

// Default mode: Armory Fit app (index.html -> dist/, bundled into the Android APK by Capacitor). Unchanged.
// `vite build --mode buddy`: standalone RackClip Buddy Web Beta (buddy/index.html -> dist-buddy/), built as a
// completely separate bundle so Armory's main chunk graph and the APK webDir are never touched. OptiPlex serves
// dist-buddy/ at /api/rackclip/buddy/app/ (LAN :8766 and Tailscale Funnel :8443).
export default defineConfig(({ mode }) => {
  if (mode === 'buddy') {
    return {
      root: `${repoRoot}buddy`,
      base: './',
      publicDir: false,
      build: {
        target: 'es2022',
        sourcemap: false,
        outDir: `${repoRoot}dist-buddy`,
        emptyOutDir: true,
      },
    };
  }
  return {
    base: './', // works from any sub-path
    build: { target: 'es2022', sourcemap: false },
    // Dev only: open http://localhost:5173/buddy/ and the Buddy API is proxied same-origin to OptiPlex.
    server: {
      proxy: {
        '/api/rackclip/buddy': { target: 'http://192.168.1.152:8766', changeOrigin: true },
      },
    },
    test: { environment: 'node', include: ['tests/**/*.test.ts'], setupFiles: ['tests/setup.ts'] },
  };
});
