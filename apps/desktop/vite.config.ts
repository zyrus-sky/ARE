import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { createHash, timingSafeEqual } from 'node:crypto'
import { readFileSync, statSync } from 'node:fs'
import type { IncomingMessage } from 'node:http'
import { fileURLToPath } from 'node:url'
import { defineConfig, type Plugin } from 'vite'

/**
 * Password gate for visits through a Cloudflare tunnel (tunnel.ps1, docs/remote-access.md).
 *
 * Cloudflare adds `cf-connecting-ip` / `cf-ray` to every request it forwards; requests made on this PC never carry
 * them, so local use needs no password. Tunnel requests need HTTP Basic credentials matching
 * data/tunnel/password.json (a salted SHA-256 written by tunnel.ps1). With no password file, tunnel requests are
 * refused: the gate fails closed. It covers the pages, the /api proxy and the live-reload WebSocket.
 */
function tunnelGate(): Plugin {
  const file = fileURLToPath(new URL('../../data/tunnel/password.json', import.meta.url))
  let cached: { mtime: number; salt: string; hash: Buffer } | null = null

  const expected = () => {
    try {
      const mtime = statSync(file).mtimeMs
      if (!cached || cached.mtime !== mtime) {
        const { salt, sha256 } = JSON.parse(readFileSync(file, 'utf8'))
        cached = { mtime, salt, hash: Buffer.from(sha256, 'hex') }
      }
      return cached
    } catch {
      cached = null
      return null
    }
  }
  const viaTunnel = (req: IncomingMessage) => Boolean(req.headers['cf-connecting-ip'] || req.headers['cf-ray'])
  const allowed = (req: IncomingMessage) => {
    const want = expected()
    const m = /^Basic\s+(.+)$/i.exec(req.headers.authorization ?? '')
    if (!want || !m) return false
    const decoded = Buffer.from(m[1], 'base64').toString('utf8')
    const password = decoded.slice(decoded.indexOf(':') + 1)
    const got = createHash('sha256').update(want.salt + password).digest()
    return got.length === want.hash.length && timingSafeEqual(got, want.hash)
  }

  return {
    name: 'are-tunnel-gate',
    configureServer(server) {
      // runs before Vite's own middleware, so it also covers the /api proxy
      server.middlewares.use((req, res, next) => {
        if (!viaTunnel(req) || allowed(req)) return next()
        if (!expected()) {
          res.statusCode = 403
          res.end('Remote access is off. Start it with tunnel.ps1 on the computer running ARE.')
          return
        }
        res.statusCode = 401
        res.setHeader('WWW-Authenticate', 'Basic realm="ARE", charset="UTF-8"')
        res.end('Password required')
      })
      server.httpServer?.prependListener('upgrade', (req, socket) => {
        if (viaTunnel(req) && !allowed(req)) socket.destroy()
      })
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [tunnelGate(), react(), tailwindcss()],
  // Tauri expects a fixed port for dev server
  server: {
    port: 1420,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
