import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";

try {
  os.setPriority(process.pid, os.constants.priority.PRIORITY_HIGH);
} catch {}

const LISTEN_HOST = process.env.ARMORY_GATEWAY_HOST || "0.0.0.0";
const LISTEN_PORT = Number(process.env.ARMORY_GATEWAY_PORT || 8766);
const CAM_ROOT = process.env.ARMORY_CAM_ROOT || "S:\\ArmoryCam";
const SUPERVISOR_STATE_PATH = path.join(CAM_ROOT, "logs", "supervisor_state.json");

export const PORTS = {
  voice: Number(process.env.ARMORY_VOICE_PORT || 8768),
  clips: Number(process.env.ARMORY_CLIPS_PORT || 8769),
  recorder: Number(process.env.ARMORY_RECORDER_PORT || 8770),
  hub: Number(process.env.ARMORY_HUB_PORT || 8772),
  legacy: Number(process.env.ARMORY_LEGACY_PORT || 8773),
  photo_vault: Number(process.env.ARMORY_PHOTO_VAULT_PORT || 8774),
  shares: Number(process.env.ARMORY_SHARES_PORT || 8775),
};

const WORKOUT_CRITICAL_SERVICES = new Set(["voice", "clips", "recorder", "hub"]);

// Persistent keep-alive agent pool for ultra-low-latency (<0.3 ms) loopback proxying,
// while streaming/SSE requests bypass pooling cleanly when needed.
const keepAliveAgent = new http.Agent({
  keepAlive: true,
  keepAliveMsecs: 30_000,
  maxSockets: 256,
  maxFreeSockets: 32,
});

function splitPathname(rawUrl) {
  const s = String(rawUrl || "/");
  const qIdx = s.indexOf("?");
  return qIdx >= 0 ? s.slice(0, qIdx) : s;
}

function hasPrefix(pathname, prefix) {
  return pathname === prefix || pathname.startsWith(prefix + "/");
}

/**
 * Deterministic route resolver mapping all 276 Armory endpoints to their discrete backend service.
 */
export function resolveBackendService(rawUrl) {
  const pathname = splitPathname(rawUrl);

  // Never allow external traffic on :8766 to hit loopback-only /internal/* RPC endpoints
  if (hasPrefix(pathname, "/internal")) {
    return { service: "blocked_internal", port: 0 };
  }

  // Tier 3 (Lowest Priority): Public Tailscale Funnel static share pages & MP4s
  if (hasPrefix(pathname, "/shares")) {
    return { service: "shares", port: PORTS.shares };
  }

  // Tier 3 (Lowest Priority): Photo Vault UI & API
  if (hasPrefix(pathname, "/photo-search") || hasPrefix(pathname, "/api/photo-vault")) {
    return { service: "photo_vault", port: PORTS.photo_vault };
  }

  // Tier 3 (Lowest Priority): 2021-2026 Legacy Lifting Archive Audit & Vault
  if (hasPrefix(pathname, "/legacy-audit") || hasPrefix(pathname, "/api/legacy")) {
    return { service: "legacy", port: PORTS.legacy };
  }

  // Tier 1 (Highest Priority): OWW ("Hey Jarvis"), Voice ASR, Room Audio RAM Ring, Clicker & Remote SSE Bus
  if (
    hasPrefix(pathname, "/api/voice") ||
    hasPrefix(pathname, "/voice-audit") ||
    hasPrefix(pathname, "/voice-auditions") ||
    hasPrefix(pathname, "/api/clicker") ||
    hasPrefix(pathname, "/api/espnow") ||
    pathname === "/api/bt-button/trigger" ||
    pathname === "/api/audio/availability" ||
    pathname === "/api/audio/clip" ||
    pathname === "/api/remote/cmd" ||
    pathname === "/api/remote/ack"
  ) {
    return { service: "voice", port: PORTS.voice };
  }

  // Tier 1 (High Priority): Auto-Clips, YOLO11n-Pose, Lift Linker, Analytics, Backfill, Clip Audit & Share Compiler
  if (
    hasPrefix(pathname, "/api/clip") ||
    hasPrefix(pathname, "/api/clips") ||
    hasPrefix(pathname, "/clips") ||
    hasPrefix(pathname, "/previews") ||
    hasPrefix(pathname, "/clip-audit") ||
    hasPrefix(pathname, "/api/sets") ||
    pathname === "/api/session/reconcile" ||
    pathname === "/api/gemini/usage" ||
    hasPrefix(pathname, "/api/calibration") ||
    hasPrefix(pathname, "/api/shares")
  ) {
    return { service: "clips", port: PORTS.clips };
  }

  // Tier 1 (High Priority): 24/7 RTSP FFmpeg Recorder, Live MJPEG/Snapshots, Bump Watchdog & DVR Tapes
  if (
    hasPrefix(pathname, "/api/session") ||
    pathname === "/api/stream" ||
    pathname === "/api/snapshot" ||
    pathname === "/api/preview.jpg" ||
    pathname === "/api/preview/refresh" ||
    hasPrefix(pathname, "/api/bump") ||
    pathname === "/api/tapes" ||
    hasPrefix(pathname, "/api/tape") ||
    pathname === "/api/bursts" ||
    hasPrefix(pathname, "/api/backup247")
  ) {
    return { service: "recorder", port: PORTS.recorder };
  }

  // Default: Gym Hub (Wallboard Relay, Denon/Cube House Audio, Room Sheet, Displays, Shows, Music, Remote UI, Calendar, Cardio, Mission Control)
  return { service: "hub", port: PORTS.hub };
}

function isLongLivedStreamPath(rawUrl) {
  const p = splitPathname(rawUrl);
  return (
    p === "/wallboard/events" ||
    p === "/api/voice/events" ||
    p === "/api/voice/meter/stream" ||
    p === "/api/shows/events" ||
    p === "/api/stream" ||
    p === "/api/tape/stream.mp4" ||
    p === "/api/clicker/trigger"
  );
}

function isLoopbackAddr(addr) {
  const s = String(addr || "").trim();
  return s === "127.0.0.1" || s === "::1" || s === "::ffff:127.0.0.1";
}

function resolveTrustedClientIp(req) {
  const remoteIp = String(req.socket?.remoteAddress || "127.0.0.1").trim();
  if (isLoopbackAddr(remoteIp)) {
    const priorXff = String(req.headers["x-forwarded-for"] || "").trim();
    if (priorXff) {
      const hops = priorXff
        .split(",")
        .map((h) => h.trim())
        .filter(Boolean);
      if (hops.length > 0) return hops[hops.length - 1];
    }
  }
  return remoteIp;
}

function buildProxyHeaders(req) {
  const headers = { ...req.headers };
  delete headers["x-armory-client-ip"];
  const remoteIp = req.socket?.remoteAddress || "127.0.0.1";
  const trustedClientIp = resolveTrustedClientIp(req);
  const priorXff = headers["x-forwarded-for"];
  headers["x-forwarded-for"] = priorXff ? `${priorXff}, ${remoteIp}` : remoteIp;
  headers["x-armory-client-ip"] = trustedClientIp;
  if (req.headers.host) headers["x-forwarded-host"] = req.headers.host;
  headers["x-forwarded-proto"] = "http";
  return headers;
}

function isAllowedOrigin(origin) {
  const raw = String(origin || "").trim();
  if (!raw) return true;
  if (raw === "capacitor://localhost" || raw === "ionic://localhost") return true;
  let u;
  try {
    u = new URL(raw);
  } catch {
    return false;
  }
  if ((u.protocol !== "http:" && u.protocol !== "https:") || !u.hostname) return false;
  const host = u.hostname.toLowerCase().replace(/\.$/, "");
  if (host === "localhost" || host === "127.0.0.1" || host === "::1" || host === "[::1]" || host.endsWith(".local")) {
    return true;
  }
  const parts = host.split(".");
  if (parts.length === 4 && parts.every((p) => /^\d+$/.test(p))) {
    const a = Number(parts[0]);
    const b = Number(parts[1]);
    if (a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31)) {
      return true;
    }
  }
  return false;
}

function addCorsFallbackHeaders(req, headersObj) {
  const origin = String(req.headers.origin || "").trim();
  if (origin) {
    if (isAllowedOrigin(origin)) {
      headersObj["Access-Control-Allow-Origin"] = origin;
      headersObj["Vary"] = "Origin";
    }
  } else {
    headersObj["Access-Control-Allow-Origin"] = "*";
  }
  headersObj["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS";
  headersObj["Access-Control-Allow-Headers"] = "Content-Type, Range";
  headersObj["Access-Control-Expose-Headers"] =
    "Content-Length, Content-Range, Accept-Ranges, X-Stream-Start-Ms, X-Stream-End-Ms";
  headersObj["Cache-Control"] = "no-store";
}

function probeBackendHealth(service, port, timeoutMs = 900) {
  return new Promise((resolve) => {
    const t0 = performance.now();
    const req = http.get(
      {
        hostname: "127.0.0.1",
        port,
        path: "/internal/health",
        timeout: timeoutMs,
      },
      (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          if (body.length < 16384) body += chunk;
        });
        res.on("end", () => {
          const latencyMs = Math.round((performance.now() - t0) * 10) / 10;
          let parsed = null;
          try {
            parsed = JSON.parse(body);
          } catch {}
          resolve({
            service,
            port,
            up: res.statusCode === 200 && Boolean(parsed?.ok),
            httpStatus: res.statusCode || 0,
            latencyMs,
            critical: WORKOUT_CRITICAL_SERVICES.has(service),
            detail: parsed,
          });
        });
      }
    );
    req.on("timeout", () => {
      req.destroy(new Error("timeout"));
    });
    req.on("error", (err) => {
      const latencyMs = Math.round((performance.now() - t0) * 10) / 10;
      resolve({
        service,
        port,
        up: false,
        httpStatus: 0,
        latencyMs,
        critical: WORKOUT_CRITICAL_SERVICES.has(service),
        error: err.message,
      });
    });
  });
}

async function handleServicesHealth(req, res) {
  const entries = Object.entries(PORTS);
  const probes = await Promise.all(entries.map(([svc, port]) => probeBackendHealth(svc, port)));
  let supState = null;
  try {
    if (fs.existsSync(SUPERVISOR_STATE_PATH)) {
      supState = JSON.parse(fs.readFileSync(SUPERVISOR_STATE_PATH, "utf8"));
    }
  } catch {}

  const servicesMap = {};
  let allHealthy = true;
  let workoutCriticalHealthy = true;
  for (const p of probes) {
    if (!p.up) {
      allHealthy = false;
      if (p.critical) workoutCriticalHealthy = false;
    }
    const supInfo = supState?.workers?.[p.service] || null;
    servicesMap[p.service] = {
      ...p,
      supervisor: supInfo,
    };
  }

  const payload = {
    ok: workoutCriticalHealthy,
    gatewayPid: process.pid,
    gatewayPort: LISTEN_PORT,
    gatewayUptimeSec: Math.round(process.uptime() * 10) / 10,
    allHealthy,
    workoutCriticalHealthy,
    supervisorPid: supState?.supervisorPid || null,
    supervisorControlPort: supState?.controlPort || null,
    services: servicesMap,
  };

  const hdrs = { "Content-Type": "application/json; charset=utf-8" };
  addCorsFallbackHeaders(req, hdrs);
  res.writeHead(workoutCriticalHealthy ? 200 : 503, hdrs);
  res.end(JSON.stringify(payload));
}

export function createGatewayServer() {
  const server = http.createServer((req, res) => {
    req.setTimeout(0);
    res.setTimeout(0);
    req.socket?.setNoDelay?.(true);

    const rawUrl = req.url || "/";
    const pathname = splitPathname(rawUrl);

    if (req.method === "OPTIONS") {
      const hdrs = {};
      addCorsFallbackHeaders(req, hdrs);
      res.writeHead(204, hdrs);
      res.end();
      return;
    }

    if (
      pathname === "/internal/prepare-shutdown" &&
      req.method === "POST" &&
      isLoopbackAddr(req.socket?.remoteAddress) &&
      process.env.ARMORY_SUPERVISOR_SECRET &&
      req.headers["x-armory-supervisor-secret"] === process.env.ARMORY_SUPERVISOR_SECRET
    ) {
      res.writeHead(200, { "Content-Type": "application/json; charset=utf-8", Connection: "close" });
      res.end(JSON.stringify({ ok: true, service: "gateway", pid: process.pid }));
      setTimeout(() => {
        try {
          keepAliveAgent.destroy();
        } catch {}
        try {
          server.close(() => process.exit(0));
        } catch {
          process.exit(0);
        }
        setTimeout(() => process.exit(0), 250).unref();
      }, 40).unref();
      return;
    }

    if (pathname === "/api/services/health" && req.method === "GET") {
      handleServicesHealth(req, res).catch((err) => {
        const hdrs = { "Content-Type": "application/json; charset=utf-8" };
        addCorsFallbackHeaders(req, hdrs);
        res.writeHead(500, hdrs);
        res.end(JSON.stringify({ ok: false, error: err.message }));
      });
      return;
    }

    const target = resolveBackendService(rawUrl);
    if (target.service === "blocked_internal") {
      const hdrs = { "Content-Type": "application/json; charset=utf-8" };
      addCorsFallbackHeaders(req, hdrs);
      res.writeHead(403, hdrs);
      res.end(JSON.stringify({ ok: false, error: "Forbidden internal route" }));
      return;
    }

    const streaming = isLongLivedStreamPath(rawUrl);
    const proxyReq = http.request(
      {
        hostname: "127.0.0.1",
        port: target.port,
        path: rawUrl,
        method: req.method || "GET",
        headers: buildProxyHeaders(req),
        agent: streaming ? false : keepAliveAgent,
      },
      (proxyRes) => {
        proxyRes.socket?.setNoDelay?.(true);
        const outHeaders = { ...proxyRes.headers, "x-armory-service": target.service };
        delete outHeaders["transfer-encoding"];
        delete outHeaders["connection"];
        delete outHeaders["keep-alive"];
        res.writeHead(proxyRes.statusCode || 502, proxyRes.statusMessage, outHeaders);
        proxyRes.pipe(res);
        proxyRes.on("error", () => {
          if (!res.destroyed) res.destroy();
        });
      }
    );

    proxyReq.setTimeout(0);
    proxyReq.on("socket", (sock) => {
      sock.setNoDelay(true);
    });

    proxyReq.on("error", (err) => {
      if (!res.headersSent) {
        const hdrs = {
          "Content-Type": "application/json; charset=utf-8",
          "Retry-After": "2",
          "X-Armory-Service": target.service,
          Connection: "close",
        };
        addCorsFallbackHeaders(req, hdrs);
        res.writeHead(503, hdrs);
        res.end(
          JSON.stringify({
            ok: false,
            restarting: true,
            service: target.service,
            error: `Armory backend '${target.service}' (127.0.0.1:${target.port}) temporarily unavailable: ${err.code || err.message}`,
          })
        );
      } else if (!res.destroyed) {
        res.destroy();
      }
    });

    res.on("close", () => {
      if (!res.writableEnded && !proxyReq.destroyed) {
        proxyReq.destroy();
      }
    });

    res.on("error", () => {
      if (!proxyReq.destroyed) proxyReq.destroy();
    });

    req.on("aborted", () => {
      if (!proxyReq.destroyed) proxyReq.destroy();
    });

    req.on("error", () => {
      if (!proxyReq.destroyed) proxyReq.destroy();
    });

    req.pipe(proxyReq);
  });

  server.requestTimeout = 0;
  server.headersTimeout = 60_000;
  server.keepAliveTimeout = 65_000;

  server.on("upgrade", (req, clientSocket, head) => {
    const rawUrl = req.url || "/";
    const target = resolveBackendService(rawUrl);
    if (target.service === "blocked_internal") {
      clientSocket.destroy();
      return;
    }
    const upstreamSocket = net.connect(target.port, "127.0.0.1", () => {
      clientSocket.setNoDelay(true);
      upstreamSocket.setNoDelay(true);
      const hdrs = buildProxyHeaders(req);
      let raw = `${req.method} ${rawUrl} HTTP/${req.httpVersion}\r\n`;
      for (const [k, v] of Object.entries(hdrs)) {
        if (Array.isArray(v)) {
          for (const item of v) raw += `${k}: ${item}\r\n`;
        } else if (v !== undefined) {
          raw += `${k}: ${v}\r\n`;
        }
      }
      raw += "\r\n";
      upstreamSocket.write(raw);
      if (head && head.length) upstreamSocket.write(head);
      upstreamSocket.pipe(clientSocket);
      clientSocket.pipe(upstreamSocket);
    });

    const tearDown = () => {
      if (!clientSocket.destroyed) clientSocket.destroy();
      if (!upstreamSocket.destroyed) upstreamSocket.destroy();
    };
    upstreamSocket.on("error", tearDown);
    clientSocket.on("error", tearDown);
  });

  return server;
}

if (import.meta.url === `file:///${process.argv[1]?.replace(/\\/g, "/")}` || process.argv[1]?.endsWith("armory_gateway.mjs")) {
  const srv = createGatewayServer();
  srv.on("error", (err) => {
    console.error(`[ARMORY-GATEWAY] Fatal listen error on ${LISTEN_HOST}:${LISTEN_PORT}:`, err.message);
    process.exit(1);
  });
  srv.listen(LISTEN_PORT, LISTEN_HOST, () => {
    console.log(
      `[ARMORY-GATEWAY] Front-door router listening on http://${LISTEN_HOST}:${LISTEN_PORT} -> ` +
        Object.entries(PORTS)
          .map(([k, v]) => `${k}:${v}`)
          .join(", ")
    );
  });
  const shutdown = () => {
    try {
      srv.close();
    } catch {}
    process.exit(0);
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
  process.on("unhandledRejection", (reason) => {
    console.error("[ARMORY-GATEWAY] Unhandled promise rejection:", reason);
  });
  process.on("uncaughtException", (err) => {
    console.error("[ARMORY-GATEWAY] Fatal uncaught exception:", err?.stack || err);
    try {
      srv.close();
    } catch {}
    process.exit(1);
  });
  const supPid = Number(process.env.ARMORY_SUPERVISOR_PID || 0);
  if (supPid > 0) {
    setInterval(() => {
      try {
        process.kill(supPid, 0);
      } catch {
        shutdown();
      }
    }, 1500).unref();
  }
}
