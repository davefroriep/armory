import { execFile, execFileSync, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import https from "node:https";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CAM_ROOT = process.env.ARMORY_CAM_ROOT || "S:\\ArmoryCam";
const LOG_DIR = path.join(CAM_ROOT, "logs");
const PID_FILE = path.join(LOG_DIR, "supervisor.pid");
const STOP_FLAG_FILE = path.join(LOG_DIR, "supervisor.stop");
const STATE_FILE = path.join(LOG_DIR, "supervisor_state.json");
const SUP_LOG = path.join(LOG_DIR, "supervisor.log");
const MAX_LOG_BYTES = 5 * 1024 * 1024;
const LOW_TIER_DELAY_MS = Number(process.env.ARMORY_LOW_TIER_DELAY_MS ?? 2500);
const REQUESTED_CONTROL_PORT = Number(process.env.ARMORY_SUPERVISOR_PORT ?? 8771);
const SUPERVISOR_SECRET = crypto.randomBytes(24).toString("hex");
const HEALTH_WATCHDOG_INTERVAL_MS = Number(process.env.ARMORY_HEALTH_WATCHDOG_MS ?? 15_000);
const STATE_HEARTBEAT_MS = Number(process.env.ARMORY_STATE_HEARTBEAT_MS ?? 300_000);
const HEALTH_PROBE_TIMEOUT_MS = 2500;
const HEALTH_STARTUP_GRACE_MS = Number(process.env.ARMORY_HEALTH_STARTUP_GRACE_MS ?? 30_000);
const HEALTH_FAIL_THRESHOLD = 3;
const RSS_WARN_MB = Number(process.env.ARMORY_RSS_WARN_MB ?? 3584);
const CRASH_LOOP_WINDOW_MS = 10 * 60_000;
const CRASH_LOOP_THRESHOLD = 3;
const NTFY_COOLDOWN_MS = 30 * 60_000;
const NTFY_TOPIC = "FroriepAntigravity";
const GATEWAY_COLD_START_WAIT_MS = Number(process.env.ARMORY_GATEWAY_COLD_WAIT_MS ?? 5000);
const GATEWAY_READY_DEPS = ["hub", "voice", "recorder"];

// Exit codes consumed by start_armory_cam.ps1 supervisor crash-recovery loop:
//   0  = explicit clean stop (with supervisor.stop flag)
//   1  = unexpected error / crash (launcher backs off & restarts)
//   75 = explicit supervisor reload (launcher restarts immediately with 0s delay)
//   78 = duplicate launch detected on control port (launcher exits cleanly if external owner is healthy)
const EX_RELOAD = 75;
const EX_ALREADY_RUNNING = 78;

const PYTHON_BIN =
  process.env.ARMORY_PYTHON_BIN ||
  (fs.existsSync("C:\\Python314\\python.exe") ? "C:\\Python314\\python.exe" : "python");
const FFMPEG_DIR = "C:\\Users\\davef\\Tools\\ffmpeg\\bin";

const WORKER_PORTS = {
  gateway: Number(process.env.ARMORY_GATEWAY_PORT || 8766),
  voice: Number(process.env.ARMORY_VOICE_PORT || 8768),
  clips: Number(process.env.ARMORY_CLIPS_PORT || 8769),
  recorder: Number(process.env.ARMORY_RECORDER_PORT || 8770),
  hub: Number(process.env.ARMORY_HUB_PORT || 8772),
  legacy: Number(process.env.ARMORY_LEGACY_PORT || 8773),
  photo_vault: Number(process.env.ARMORY_PHOTO_VAULT_PORT || 8774),
  shares: Number(process.env.ARMORY_SHARES_PORT || 8775),
};

const WORKOUT_PROTECTED_TARGETS = new Set(["gateway", "voice", "recorder", "clips", "hub"]);
const TIER3_TARGETS = ["legacy", "photo_vault", "shares"];

fs.mkdirSync(LOG_DIR, { recursive: true });

const OS_PRIORITY_MAP = {
  idle: os.constants.priority.PRIORITY_LOW,
  below_normal: os.constants.priority.PRIORITY_BELOW_NORMAL,
  normal: os.constants.priority.PRIORITY_NORMAL,
  above_normal: os.constants.priority.PRIORITY_ABOVE_NORMAL,
  high: os.constants.priority.PRIORITY_HIGH,
};

function applyChildOsPriority(pid, priorityName) {
  if (!pid || !priorityName) return;
  const prioConst = OS_PRIORITY_MAP[String(priorityName).toLowerCase()];
  if (prioConst === undefined) return;
  try {
    os.setPriority(pid, prioConst);
  } catch {}
}

function rotateLogIfNeeded(logPath) {
  try {
    if (fs.existsSync(logPath) && fs.statSync(logPath).size > MAX_LOG_BYTES) {
      const prev = `${logPath}.prev`;
      if (fs.existsSync(prev)) fs.unlinkSync(prev);
      fs.renameSync(logPath, prev);
    }
  } catch {}
}

class RotatingLogSink {
  constructor(logPath, maxBytes = MAX_LOG_BYTES, onErr = null) {
    this.logPath = logPath;
    this.maxBytes = maxBytes;
    this.onErr = onErr;
    this.bytesWritten = 0;
    this.stream = null;
    this._open();
  }
  _open() {
    rotateLogIfNeeded(this.logPath);
    try {
      this.bytesWritten = fs.existsSync(this.logPath) ? fs.statSync(this.logPath).size : 0;
    } catch {
      this.bytesWritten = 0;
    }
    this.stream = fs.createWriteStream(this.logPath, { flags: "a" });
    this.stream.on("error", (err) => {
      if (typeof this.onErr === "function") this.onErr(err);
    });
  }
  write(chunk) {
    if (!chunk || !chunk.length) return;
    if (this.bytesWritten + chunk.length > this.maxBytes) {
      this._rotateNow();
    }
    try {
      this.stream?.write(chunk);
      this.bytesWritten += chunk.length;
    } catch {}
  }
  _rotateNow() {
    try {
      this.stream?.end();
    } catch {}
    this.stream = null;
    try {
      const prev = `${this.logPath}.prev`;
      if (fs.existsSync(prev)) fs.unlinkSync(prev);
      if (fs.existsSync(this.logPath)) fs.renameSync(this.logPath, prev);
    } catch {}
    this._open();
  }
  end() {
    try {
      this.stream?.end();
    } catch {}
    this.stream = null;
  }
}

const lastNtfyByKey = new Map();
function sendSupervisorNtfy(key, title, message, url = "http://192.168.1.152:8766/") {
  if (process.env.ARMORY_SUPERVISOR_NO_NTFY === "1" || REQUESTED_CONTROL_PORT === 0) return;
  const now = Date.now();
  const prev = lastNtfyByKey.get(key) || 0;
  if (now - prev < NTFY_COOLDOWN_MS) return;
  lastNtfyByKey.set(key, now);
  try {
    const body = Buffer.from(String(message), "utf8");
    const req = https.request(
      {
        hostname: "ntfy.sh",
        path: `/${NTFY_TOPIC}`,
        method: "POST",
        timeout: 8000,
        headers: {
          Title: title,
          Priority: "high",
          Tags: "warning,rotating_light",
          Click: url,
          "Content-Type": "text/plain; charset=utf-8",
          "Content-Length": String(body.length),
        },
      },
      (res) => res.resume()
    );
    req.on("error", () => {});
    req.on("timeout", () => req.destroy());
    req.write(body);
    req.end();
  } catch {}
}

function logSup(msg) {
  rotateLogIfNeeded(SUP_LOG);
  const line = `${new Date().toISOString()} [SUPERVISOR] ${msg}\n`;
  try {
    fs.appendFileSync(SUP_LOG, line, "utf8");
  } catch {}
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function formatExitCodeHex(code) {
  if (code === null || code === undefined || Number.isNaN(Number(code))) return null;
  const u32 = Number(code) >>> 0;
  return "0x" + u32.toString(16).toUpperCase().padStart(8, "0");
}

function snapshotProcessRssMbMap() {
  return new Promise((resolve) => {
    const out = new Map();
    if (process.platform !== "win32") {
      resolve(out);
      return;
    }
    execFile(
      "tasklist.exe",
      ["/FO", "CSV", "/NH"],
      { windowsHide: true, timeout: 3000, maxBuffer: 4 * 1024 * 1024 },
      (err, stdout) => {
        if (err || !stdout) {
          resolve(out);
          return;
        }
        for (const rawLine of String(stdout).split(/\r?\n/)) {
          const line = rawLine.trim();
          if (!line.startsWith('"')) continue;
          const cols = line.slice(1, -1).split('","');
          if (cols.length < 5) continue;
          const pid = Number(cols[1]);
          const kbMatch = String(cols[4]).replace(/[^0-9]/g, "");
          if (Number.isFinite(pid) && pid > 0 && kbMatch) {
            out.set(pid, Math.round((Number(kbMatch) / 1024) * 10) / 10);
          }
        }
        resolve(out);
      }
    );
  });
}

function isLoopbackAddr(addr) {
  const s = String(addr || "").trim();
  return s === "127.0.0.1" || s === "::1" || s === "::ffff:127.0.0.1";
}

function loopbackHttpJson(port, method, urlPath, bodyObj = null, timeoutMs = 1500, extraHeaders = {}) {
  return new Promise((resolve) => {
    const rawBody = bodyObj !== null ? Buffer.from(JSON.stringify(bodyObj), "utf8") : null;
    const headers = { Accept: "application/json", ...extraHeaders };
    if (rawBody) {
      headers["Content-Type"] = "application/json";
      headers["Content-Length"] = String(rawBody.length);
    }
    const req = http.request(
      {
        hostname: "127.0.0.1",
        port,
        path: urlPath,
        method,
        headers,
        timeout: timeoutMs,
      },
      (res) => {
        let buf = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          if (buf.length < 32768) buf += chunk;
        });
        res.on("end", () => {
          let parsed = null;
          try {
            parsed = JSON.parse(buf);
          } catch {}
          resolve({ status: res.statusCode || 0, data: parsed });
        });
      }
    );
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", () => resolve({ status: 0, data: null }));
    if (rawBody) req.write(rawBody);
    req.end();
  });
}

const baseEnv = {
  ...process.env,
  ARMORY_CAM_ROOT: CAM_ROOT,
  PYTHONUTF8: "1",
  PYTHONIOENCODING: "utf-8",
};
if (fs.existsSync(FFMPEG_DIR)) {
  baseEnv.PATH = `${FFMPEG_DIR};${baseEnv.PATH || ""}`;
  baseEnv.ARMORY_CAM_FFMPEG = baseEnv.ARMORY_CAM_FFMPEG || path.join(FFMPEG_DIR, "ffmpeg.exe");
  baseEnv.ARMORY_CAM_FFPROBE = baseEnv.ARMORY_CAM_FFPROBE || path.join(FFMPEG_DIR, "ffprobe.exe");
}

const WORKER_SPECS = [
  {
    name: "gateway",
    tier: "front_door",
    priority: "high",
    cmd: process.execPath,
    args: [path.join(__dirname, "armory_gateway.mjs")],
    delayMs: 0,
    env: { ARMORY_SUPERVISOR_SECRET: SUPERVISOR_SECRET },
  },
  {
    name: "recorder",
    tier: "tier1_workout_critical",
    priority: "high",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_recorder.py")],
    delayMs: 0,
    env: { ARMORY_SERVICE_ROLE: "recorder" },
  },
  {
    name: "voice",
    tier: "tier1_workout_critical",
    priority: "high",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_voice.py")],
    delayMs: 0,
    env: { ARMORY_SERVICE_ROLE: "voice" },
  },
  {
    name: "hub",
    tier: "tier1_workout_critical",
    priority: "above_normal",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_hub.py")],
    delayMs: 0,
    env: { ARMORY_SERVICE_ROLE: "hub" },
  },
  {
    name: "clips",
    tier: "tier1_workout_critical",
    priority: "above_normal",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_clips.py")],
    delayMs: 0,
    env: { ARMORY_SERVICE_ROLE: "clips" },
  },
  {
    name: "shares",
    tier: "tier3_public_static",
    priority: "below_normal",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_shares.py")],
    delayMs: LOW_TIER_DELAY_MS,
    env: { CUDA_VISIBLE_DEVICES: "" },
  },
  {
    name: "legacy",
    tier: "tier3_niche_addon",
    priority: "below_normal",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_legacy.py")],
    delayMs: LOW_TIER_DELAY_MS,
    env: { CUDA_VISIBLE_DEVICES: "" },
  },
  {
    name: "photo_vault",
    tier: "tier3_niche_addon",
    priority: "below_normal",
    cmd: PYTHON_BIN,
    args: [path.join(__dirname, "service_photo_vault.py")],
    delayMs: LOW_TIER_DELAY_MS,
    env: { CUDA_VISIBLE_DEVICES: "", ARMORY_VAULT_NO_INCREMENTAL_AI: "1" },
  },
];

const ALL_WORKER_NAMES = WORKER_SPECS.map((s) => s.name);
// Restart backends first and front-door gateway last during full cluster restarts
const CLUSTER_RESTART_ORDER = [
  "recorder",
  "voice",
  "hub",
  "clips",
  "shares",
  "legacy",
  "photo_vault",
  "gateway",
];

const disabledSet = new Set(
  String(process.env.ARMORY_DISABLED_SERVICES || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
);

let shuttingDown = false;
let boundControlPort = REQUESTED_CONTROL_PORT;
const activeChildren = new Map();
const workerControllers = new Map();
const workerStates = {};
let controlQueue = Promise.resolve();
let healthWatchdogTimer = null;
let healthWatchdogRunning = false;
let lastRssHeartbeatMs = 0;
const lastRssWarnByWorker = new Map();

function persistSupervisorState() {
  const payload = {
    supervisorPid: process.pid,
    controlPort: boundControlPort,
    updatedAt: new Date().toISOString(),
    camRoot: CAM_ROOT,
    workers: workerStates,
  };
  const tmp = `${STATE_FILE}.${process.pid}.tmp`;
  try {
    fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), "utf8");
    fs.renameSync(tmp, STATE_FILE);
  } catch {
    try {
      if (fs.existsSync(tmp)) fs.unlinkSync(tmp);
    } catch {}
  }
}

function killChildTreeSync(child) {
  if (!child) return;
  try {
    child.kill("SIGTERM");
  } catch {}
  if (process.platform === "win32" && child.pid) {
    try {
      execFileSync("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
        timeout: 4000,
      });
    } catch {}
  }
}

async function requestWorkerPrepareShutdown(name, timeoutMs = 4000) {
  const port = WORKER_PORTS[name];
  if (!port) return false;
  const extraHeaders =
    name === "gateway" ? { "X-Armory-Supervisor-Secret": SUPERVISOR_SECRET } : {};
  const res = await loopbackHttpJson(
    port,
    "POST",
    "/internal/prepare-shutdown",
    { reason: "supervisor_control" },
    timeoutMs,
    extraHeaders
  );
  return res.status === 200 && Boolean(res.data?.ok);
}

async function detectWorkoutActivity() {
  const reasons = [];
  const nowMs = Date.now();
  const maxAgeMs = 7200 * 1000;

  try {
    const sessPath = path.join(CAM_ROOT, "active_session.json");
    if (fs.existsSync(sessPath)) {
      const doc = JSON.parse(fs.readFileSync(sessPath, "utf8"));
      if (doc && doc.recording) {
        const upd = Number(doc.updatedAtMs || doc.startedAtMs || 0);
        if (upd <= 0 || nowMs - upd <= maxAgeMs) {
          reasons.push(
            `disk:active_session(${doc.sessionId || "recording"}${doc.paused ? ",paused" : ""})`
          );
        }
      }
    }
  } catch {}

  try {
    const rtPath = path.join(CAM_ROOT, "workout_runtime.json");
    if (fs.existsSync(rtPath)) {
      const doc = JSON.parse(fs.readFileSync(rtPath, "utf8"));
      if (doc && (doc.workoutActive || doc.recording)) {
        const upd = Number(doc.updatedAtMs || 0);
        if (upd > 0 && nowMs - upd <= maxAgeMs) {
          reasons.push(`disk:workout_runtime(${doc.mode || "active"})`);
        }
      }
    }
  } catch {}

  const [recProbe, hubProbe, clipsProbe] = await Promise.all([
    disabledSet.has("recorder")
      ? Promise.resolve(null)
      : loopbackHttpJson(WORKER_PORTS.recorder, "GET", "/internal/recorder/state?light=1&include_preview=0", null, 450),
    disabledSet.has("hub")
      ? Promise.resolve(null)
      : loopbackHttpJson(WORKER_PORTS.hub, "GET", "/internal/hub/voice-flags", null, 450),
    disabledSet.has("clips")
      ? Promise.resolve(null)
      : loopbackHttpJson(WORKER_PORTS.clips, "GET", "/internal/clips/state", null, 450),
  ]);

  if (recProbe?.status === 200 && recProbe.data?.recording) {
    reasons.push(`recorder:recording(${recProbe.data.activeSessionId || "session"})`);
  }
  if (hubProbe?.status === 200 && hubProbe.data?.workoutActive) {
    reasons.push("hub:wallboardWorkoutActive");
  }
  if (clipsProbe?.status === 200 && clipsProbe.data?.armedClip) {
    reasons.push(`clips:armedClip(${clipsProbe.data.armedClip.camera || "armed"})`);
  }

  return {
    active: reasons.length > 0,
    reasons,
  };
}

function superviseWorker(spec, opts = {}) {
  if (disabledSet.has(spec.name)) {
    workerStates[spec.name] = { status: "disabled", tier: spec.tier };
    persistSupervisorState();
    return;
  }

  const outLogPath = path.join(LOG_DIR, `${spec.name}_stdout.log`);
  let backoffMs = 2000;
  let restarts = 0;
  let adminRestarts = 0;
  let watchdogRestarts = 0;
  let currentChild = null;
  let currentStartedMs = 0;
  let healthFailStreak = 0;
  let retryTimer = null;
  let startupTimer = null;
  const crashTimestamps = [];

  workerStates[spec.name] = {
    status: "pending",
    tier: spec.tier,
    priority: spec.priority,
    pid: null,
    restarts: 0,
    adminRestarts: 0,
    watchdogRestarts: 0,
    startedAt: null,
    rssMb: null,
    degraded: [],
    healthFailStreak: 0,
    lastHealthOkAt: null,
    lastHealthError: null,
    lastExitCode: null,
    lastExitCodeHex: null,
    lastUptimeSec: null,
    lastRssMb: null,
    lastStderrTail: [],
  };
  persistSupervisorState();

  function launch() {
    if (shuttingDown) return null;
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    if (startupTimer) {
      clearTimeout(startupTimer);
      startupTimer = null;
    }
    const outSink = new RotatingLogSink(outLogPath, MAX_LOG_BYTES, (err) => {
      logSup(`Log stream error for ${spec.name}: ${err.message}`);
    });
    const startedMs = Date.now();
    currentStartedMs = startedMs;
    healthFailStreak = 0;
    const stderrRing = [];
    let stderrCarry = "";

    const child = spawn(spec.cmd, spec.args, {
      cwd: __dirname,
      env: {
        ...baseEnv,
        ...spec.env,
        ARMORY_SUPERVISOR_PID: String(process.pid),
        ARMORY_SUPERVISOR_PORT: String(boundControlPort),
      },
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });

    currentChild = child;
    applyChildOsPriority(child.pid, spec.priority);
    activeChildren.set(spec.name, child);
    const prevState = workerStates[spec.name] || {};
    workerStates[spec.name] = {
      status: "running",
      tier: spec.tier,
      priority: spec.priority,
      pid: child.pid || null,
      restarts,
      adminRestarts,
      watchdogRestarts,
      startedAt: new Date(startedMs).toISOString(),
      rssMb: null,
      degraded: [],
      healthFailStreak: 0,
      lastHealthOkAt: prevState.lastHealthOkAt ?? null,
      lastHealthError: null,
      lastExitCode: prevState.lastExitCode ?? null,
      lastExitCodeHex: prevState.lastExitCodeHex ?? null,
      lastUptimeSec: prevState.lastUptimeSec ?? null,
      lastRssMb: prevState.lastRssMb ?? null,
      lastStderrTail: prevState.lastStderrTail ?? [],
    };
    persistSupervisorState();
    logSup(`Started ${spec.name} (pid=${child.pid}, tier=${spec.tier}, priority=${spec.priority})`);

    child.stdout.on("data", (chunk) => {
      outSink.write(chunk);
    });
    child.stderr.on("data", (chunk) => {
      outSink.write(chunk);
      const text = stderrCarry + String(chunk || "");
      const parts = text.split(/\r?\n/);
      stderrCarry = parts.pop() || "";
      for (const line of parts) {
        const clean = line.trim();
        if (!clean) continue;
        stderrRing.push(clean.length > 240 ? clean.slice(0, 240) + "…" : clean);
        if (stderrRing.length > 12) stderrRing.shift();
      }
    });

    child.on("exit", (code, signal) => {
      if (stderrCarry.trim()) {
        const clean = stderrCarry.trim();
        stderrRing.push(clean.length > 240 ? clean.slice(0, 240) + "…" : clean);
        if (stderrRing.length > 12) stderrRing.shift();
        stderrCarry = "";
      }
      if (activeChildren.get(spec.name) === child) {
        activeChildren.delete(spec.name);
      }
      if (currentChild === child) {
        currentChild = null;
      }
      try {
        outSink.end();
      } catch {}
      const uptimeSec = Math.round(((Date.now() - startedMs) / 1000) * 10) / 10;
      const lastRssMb = workerStates[spec.name]?.rssMb ?? null;
      const exitHex = formatExitCodeHex(code);
      const stderrTail = stderrRing.slice(-8);
      if (shuttingDown || child._intentionalStop) {
        return;
      }

      restarts += 1;
      const nowCrashMs = Date.now();
      crashTimestamps.push(nowCrashMs);
      while (crashTimestamps.length > 0 && nowCrashMs - crashTimestamps[0] > CRASH_LOOP_WINDOW_MS) {
        crashTimestamps.shift();
      }
      if (crashTimestamps.length >= CRASH_LOOP_THRESHOLD) {
        const alertMsg =
          `Armory worker '${spec.name}' crashed ${crashTimestamps.length}x in 10m ` +
          `(code=${code}${exitHex ? ` [${exitHex}]` : ""}, uptime=${uptimeSec.toFixed(1)}s).` +
          (stderrTail.length > 0 ? ` Last stderr: ${stderrTail.slice(-2).join(" | ")}` : "");
        logSup(`ALERT [CRASH-LOOP] ${alertMsg}`);
        sendSupervisorNtfy(`crashloop:${spec.name}`, `Armory Crash Loop: ${spec.name}`, alertMsg);
      }
      if (uptimeSec >= 60) {
        backoffMs = 2000;
      }
      workerStates[spec.name] = {
        status: "restarting",
        tier: spec.tier,
        priority: spec.priority,
        pid: null,
        restarts,
        adminRestarts,
        watchdogRestarts,
        startedAt: null,
        rssMb: null,
        healthFailStreak: 0,
        lastHealthOkAt: workerStates[spec.name]?.lastHealthOkAt ?? null,
        lastHealthError: workerStates[spec.name]?.lastHealthError ?? null,
        lastExitCode: code,
        lastExitCodeHex: exitHex,
        lastSignal: signal,
        lastUptimeSec: uptimeSec,
        lastRssMb,
        lastStderrTail: stderrTail,
        nextRetryMs: backoffMs,
      };
      persistSupervisorState();
      const tailSummary = stderrTail.length > 0 ? ` | stderrTail: ${stderrTail.slice(-4).join(" || ")}` : "";
      logSup(
        `Worker ${spec.name} exited (code=${code}${exitHex ? ` [${exitHex}]` : ""}, signal=${signal}, uptime=${uptimeSec.toFixed(1)}s, rss=${lastRssMb !== null ? `${lastRssMb}MB` : "?"}); restarting in ${backoffMs}ms...${tailSummary}`
      );
      retryTimer = setTimeout(launch, backoffMs);
      backoffMs = Math.min(30_000, backoffMs * 2);
    });

    child.on("error", (err) => {
      logSup(`Spawn error for ${spec.name}: ${err.message}`);
    });

    return child;
  }

  async function stopControlled(reason = "admin_restart") {
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    if (startupTimer) {
      clearTimeout(startupTimer);
      startupTimer = null;
    }
    const oldChild = currentChild;
    const previousPid = oldChild?.pid || null;
    if (!oldChild) {
      return { previousPid: null, drainedCleanly: true };
    }
    oldChild._intentionalStop = true;
    workerStates[spec.name] = {
      ...workerStates[spec.name],
      status: "draining",
    };
    persistSupervisorState();

    const alreadyExited = oldChild.exitCode !== null || oldChild.signalCode !== null;
    const exitPromise = alreadyExited
      ? Promise.resolve(true)
      : new Promise((resolve) => oldChild.once("exit", () => resolve(true)));

    let drainedCleanly = false;
    if (!alreadyExited) {
      const prepareTimeoutMs = spec.name === "voice" ? 5000 : 4000;
      const drainWaitMs = spec.name === "voice" ? 5000 : 2000;
      drainedCleanly = await requestWorkerPrepareShutdown(spec.name, prepareTimeoutMs);
      await Promise.race([exitPromise, sleep(drainWaitMs)]);
    }

    if (oldChild.exitCode === null && oldChild.signalCode === null) {
      killChildTreeSync(oldChild);
      await Promise.race([exitPromise, sleep(2000)]);
    }
    logSup(
      `Stopped ${spec.name} (${reason}, pid=${previousPid}, drainedCleanly=${drainedCleanly})`
    );
    return { previousPid, drainedCleanly };
  }

  async function restartControlled(relaunchDelayMs = 0, reason = "targeted_restart") {
    const { previousPid, drainedCleanly } = await stopControlled(reason);
    if (relaunchDelayMs > 0 && !shuttingDown) {
      await sleep(relaunchDelayMs);
    }
    backoffMs = 2000;
    if (reason === "health_watchdog") {
      watchdogRestarts += 1;
    } else {
      adminRestarts += 1;
    }
    const newChild = launch();
    return {
      service: spec.name,
      previousPid,
      newPid: newChild?.pid || null,
      drainedCleanly,
      adminRestarts,
      watchdogRestarts,
    };
  }

  workerControllers.set(spec.name, {
    spec,
    launch,
    stopControlled,
    restartControlled,
    getRuntimeInfo: () => ({
      child: currentChild,
      pid: currentChild?.pid || null,
      startedMs: currentStartedMs,
      healthFailStreak,
      setHealthOk: (rssMb, degradedList = []) => {
        const st = workerStates[spec.name];
        const prevFail = healthFailStreak;
        const prevDeg = JSON.stringify(st?.degraded || []);
        const nextDegArr = Array.isArray(degradedList) ? degradedList.map(String) : [];
        const nextDeg = JSON.stringify(nextDegArr);
        healthFailStreak = 0;
        if (st) {
          st.healthFailStreak = 0;
          st.lastHealthOkAt = new Date().toISOString();
          st.lastHealthError = null;
          st.degraded = nextDegArr;
          if (rssMb !== null && rssMb !== undefined) st.rssMb = rssMb;
        }
        return prevFail > 0 || prevDeg !== nextDeg;
      },
      recordHealthFailure: (errMsg, rssMb) => {
        healthFailStreak += 1;
        const st = workerStates[spec.name];
        if (st) {
          st.healthFailStreak = healthFailStreak;
          st.lastHealthError = errMsg;
          if (rssMb !== null && rssMb !== undefined) st.rssMb = rssMb;
        }
        return healthFailStreak;
      },
      resetHealthFailStreak: () => {
        healthFailStreak = 0;
        const st = workerStates[spec.name];
        if (st) st.healthFailStreak = 0;
      },
      updateRss: (rssMb) => {
        const st = workerStates[spec.name];
        if (st && rssMb !== null && rssMb !== undefined) st.rssMb = rssMb;
      },
    }),
  });

  if (opts.deferLaunch) {
    return;
  }
  if (spec.delayMs > 0) {
    startupTimer = setTimeout(launch, spec.delayMs);
  } else {
    launch();
  }
}

async function runHealthWatchdogTick() {
  if (shuttingDown || healthWatchdogRunning) return;
  healthWatchdogRunning = true;
  try {
    const nowMs = Date.now();
    const heartbeatDue = lastRssHeartbeatMs === 0 || nowMs - lastRssHeartbeatMs >= STATE_HEARTBEAT_MS;
    const rssMap = heartbeatDue ? await snapshotProcessRssMbMap() : new Map();
    if (heartbeatDue) {
      lastRssHeartbeatMs = nowMs;
    }
    let stateChanged = heartbeatDue;
    const toRestart = [];
    const probes = [];

    for (const [name, ctrl] of workerControllers.entries()) {
      const info = ctrl.getRuntimeInfo();
      const rssMb = info.pid && rssMap.size > 0 ? (rssMap.get(info.pid) ?? null) : null;
      if (rssMb !== null) {
        info.updateRss(rssMb);
        if (rssMb >= RSS_WARN_MB) {
          const lastW = lastRssWarnByWorker.get(name) || 0;
          if (nowMs - lastW >= 30 * 60_000) {
            lastRssWarnByWorker.set(name, nowMs);
            logSup(`WARN [RSS-LEAK] Worker ${name} (pid=${info.pid}) high memory: ${rssMb}MB (>= ${RSS_WARN_MB}MB)`);
          }
        }
      }
      if (disabledSet.has(name)) continue;
      if (!info.child || info.child._intentionalStop || workerStates[name]?.status !== "running") continue;
      const port = WORKER_PORTS[name];
      if (!port) continue;
      const uptimeMs = info.startedMs > 0 ? nowMs - info.startedMs : 0;
      if (uptimeMs < HEALTH_STARTUP_GRACE_MS) continue;

      const extraHdrs = name === "gateway" ? { "X-Armory-Supervisor-Secret": SUPERVISOR_SECRET } : {};
      probes.push(
        loopbackHttpJson(port, "GET", "/internal/health", null, HEALTH_PROBE_TIMEOUT_MS, extraHdrs).then((res) => {
          const curInfo = ctrl.getRuntimeInfo();
          if (shuttingDown || !curInfo.child || curInfo.child !== info.child || curInfo.child._intentionalStop) {
            return;
          }
          const curRss = curInfo.pid && rssMap.size > 0
            ? (rssMap.get(curInfo.pid) ?? workerStates[name]?.rssMb ?? null)
            : (workerStates[name]?.rssMb ?? null);
          if (res.status === 200 && Boolean(res.data?.ok)) {
            if (curInfo.setHealthOk(curRss, res.data?.degraded || [])) {
              stateChanged = true;
            }
          } else {
            stateChanged = true;
            const errMsg = res.status ? `HTTP ${res.status}` : "timeout/unreachable";
            const streak = curInfo.recordHealthFailure(errMsg, curRss);
            const upSec = (Date.now() - curInfo.startedMs) / 1000;
            if (streak >= HEALTH_FAIL_THRESHOLD) {
              const msg = `Worker ${name} unresponsive on /internal/health (${streak}/${HEALTH_FAIL_THRESHOLD} consecutive failures, pid=${curInfo.pid}, uptime=${upSec.toFixed(1)}s, rss=${curRss !== null ? `${curRss}MB` : "?"}, err=${errMsg}); triggering controlled restart!`;
              logSup(`ERROR [HEALTH-WATCHDOG] ${msg}`);
              sendSupervisorNtfy(`hang:${name}`, `Armory Health Watchdog Restarted ${name}`, msg);
              curInfo.resetHealthFailStreak();
              toRestart.push(name);
            } else {
              logSup(
                `WARN [HEALTH-WATCHDOG] Worker ${name} /internal/health failed (${streak}/${HEALTH_FAIL_THRESHOLD}, pid=${curInfo.pid}, uptime=${upSec.toFixed(1)}s, rss=${curRss !== null ? `${curRss}MB` : "?"}, err=${errMsg})`
              );
            }
          }
        })
      );
    }

    await Promise.allSettled(probes);
    if (stateChanged) {
      persistSupervisorState();
    }

    for (const svcName of toRestart) {
      if (shuttingDown) break;
      const ctrl = workerControllers.get(svcName);
      if (!ctrl) continue;
      const task = () => ctrl.restartControlled(0, "health_watchdog");
      const next = controlQueue.then(task, task);
      controlQueue = next.catch((err) => {
        logSup(`ERROR [HEALTH-WATCHDOG] Controlled restart for ${svcName} failed: ${err?.message || err}`);
      });
    }
  } catch (err) {
    logSup(`WARN [HEALTH-WATCHDOG] Tick error: ${err?.message || err}`);
  } finally {
    healthWatchdogRunning = false;
  }
}

async function waitForColdStartBackendsAndLaunchGateway() {
  const gwCtrl = workerControllers.get("gateway");
  if (!gwCtrl || disabledSet.has("gateway")) return;
  const deps = GATEWAY_READY_DEPS.filter((name) => !disabledSet.has(name) && WORKER_PORTS[name]);
  const t0 = Date.now();
  const deadline = t0 + Math.max(0, GATEWAY_COLD_START_WAIT_MS);
  let pending = [...deps];

  while (!shuttingDown && pending.length > 0 && Date.now() < deadline) {
    const checks = await Promise.all(
      pending.map(async (name) => {
        const res = await loopbackHttpJson(WORKER_PORTS[name], "GET", "/internal/health", null, 500);
        return { name, ok: res.status === 200 && Boolean(res.data?.ok) };
      })
    );
    pending = checks.filter((c) => !c.ok).map((c) => c.name);
    if (pending.length === 0) break;
    await sleep(Math.min(250, Math.max(50, deadline - Date.now())));
  }

  if (shuttingDown) return;
  const waitedMs = Date.now() - t0;
  if (pending.length === 0) {
    logSup(`Cold-start readiness satisfied (${deps.join(", ")} healthy in ${waitedMs}ms) -> launching gateway`);
  } else {
    logSup(
      `Cold-start wait cap (${waitedMs}ms) reached (still warming: ${pending.join(", ")}) -> launching gateway`
    );
  }
  gwCtrl.launch();
}

function expandServiceTargets(rawInput) {
  const tokens = [];
  const items = Array.isArray(rawInput) ? rawInput : [rawInput];
  for (const item of items) {
    for (const part of String(item || "").split(",")) {
      const clean = part.trim().toLowerCase();
      if (clean) tokens.push(clean);
    }
  }
  if (tokens.length === 0) tokens.push("all");

  const resolved = [];
  const seen = new Set();
  const unknown = [];
  const disabled = [];

  function addTarget(name) {
    if (disabledSet.has(name)) {
      if (!disabled.includes(name)) disabled.push(name);
      return;
    }
    if (!seen.has(name)) {
      seen.add(name);
      resolved.push(name);
    }
  }

  for (const tok of tokens) {
    if (tok === "all" || tok === "cluster") {
      for (const name of CLUSTER_RESTART_ORDER) {
        if (!disabledSet.has(name)) addTarget(name);
      }
    } else if (tok === "tier3") {
      for (const name of TIER3_TARGETS) {
        if (!disabledSet.has(name)) addTarget(name);
      }
    } else if (ALL_WORKER_NAMES.includes(tok)) {
      addTarget(tok);
    } else {
      unknown.push(tok);
    }
  }

  return { targets: resolved, unknown, disabled };
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let raw = "";
    req.setEncoding("utf8");
    req.on("data", (chunk) => {
      raw += chunk;
      if (raw.length > 65536) {
        reject(new Error("Payload too large"));
        req.destroy();
      }
    });
    req.on("end", () => {
      if (!raw.trim()) {
        resolve({});
        return;
      }
      try {
        resolve(JSON.parse(raw));
      } catch (err) {
        reject(new Error(`Invalid JSON: ${err.message}`));
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res, code, payload) {
  res.writeHead(code, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
  });
  res.end(JSON.stringify(payload));
}

function removeOwnPidFile() {
  try {
    if (fs.existsSync(PID_FILE) && Number(fs.readFileSync(PID_FILE, "utf8").trim()) === process.pid) {
      fs.unlinkSync(PID_FILE);
    }
  } catch {}
}

let controlServer = null;

async function shutdownAllGraceful(reason, exitCode = 0, writeStopFlag = false) {
  if (shuttingDown) return;
  shuttingDown = true;
  if (healthWatchdogTimer) {
    clearInterval(healthWatchdogTimer);
    healthWatchdogTimer = null;
  }
  if (writeStopFlag) {
    try {
      fs.writeFileSync(
        STOP_FLAG_FILE,
        JSON.stringify({ reason, pid: process.pid, stoppedAt: new Date().toISOString() }),
        "utf8"
      );
    } catch {}
  }
  logSup(`Shutting down all Armory services (${reason}, exitCode=${exitCode}, stopFlag=${writeStopFlag})...`);

  const controllers = Array.from(workerControllers.values());
  await Promise.allSettled(controllers.map((c) => c.stopControlled(reason)));

  for (const [name, child] of activeChildren.entries()) {
    killChildTreeSync(child);
    logSup(`Force-stopped remaining worker ${name} (pid=${child.pid})`);
  }
  activeChildren.clear();
  try {
    controlServer?.close();
  } catch {}
  removeOwnPidFile();
  process.exit(exitCode);
}

function shutdownAllSync(reason, exitCode = 1) {
  if (shuttingDown) return;
  shuttingDown = true;
  if (healthWatchdogTimer) {
    clearInterval(healthWatchdogTimer);
    healthWatchdogTimer = null;
  }
  logSup(`Immediate synchronous shutdown (${reason}, exitCode=${exitCode})...`);
  for (const [name, child] of activeChildren.entries()) {
    child._intentionalStop = true;
    killChildTreeSync(child);
    logSup(`Stopped ${name} (pid=${child.pid})`);
  }
  activeChildren.clear();
  try {
    controlServer?.close();
  } catch {}
  removeOwnPidFile();
  process.exit(exitCode);
}

controlServer = http.createServer(async (req, res) => {
  if (!isLoopbackAddr(req.socket?.remoteAddress)) {
    sendJson(res, 403, { ok: false, error: "Loopback only" });
    return;
  }

  const pathname = String(req.url || "/").split("?")[0];

  try {
    if (pathname === "/internal/supervisor/status" && req.method === "GET") {
      const workout = await detectWorkoutActivity();
      sendJson(res, 200, {
        ok: true,
        service: "supervisor",
        supervisorPid: process.pid,
        controlPort: boundControlPort,
        camRoot: CAM_ROOT,
        uptimeSec: Math.round(process.uptime() * 10) / 10,
        workout,
        workers: workerStates,
      });
      return;
    }

    if (pathname === "/internal/supervisor/restart" && req.method === "POST") {
      const body = await readJsonBody(req);
      const force = Boolean(body?.force);
      const { targets, unknown, disabled } = expandServiceTargets(body?.services ?? body?.service ?? "all");

      if (unknown.length > 0) {
        sendJson(res, 400, {
          ok: false,
          error: `Unknown service target(s): ${unknown.join(", ")}. Valid targets: ${ALL_WORKER_NAMES.join(", ")}, tier3, all`,
        });
        return;
      }
      if (targets.length === 0) {
        sendJson(res, 400, {
          ok: false,
          error: `Requested service(s) are disabled: ${disabled.join(", ")}`,
        });
        return;
      }

      const protectedTargets = targets.filter((t) => WORKOUT_PROTECTED_TARGETS.has(t));
      const workout = await detectWorkoutActivity();
      if (protectedTargets.length > 0 && workout.active && !force) {
        const msg =
          `Refusing to restart workout-critical service(s) [${protectedTargets.join(", ")}] ` +
          `while workout/recording is active (${workout.reasons.join("; ")}). Pass -Force to override.`;
        logSup(`BLOCKED restart [${targets.join(", ")}]: ${msg}`);
        sendJson(res, 409, {
          ok: false,
          blockedByWorkout: true,
          blockedTargets: protectedTargets,
          workout,
          error: msg,
        });
        return;
      }

      const runRestartBatch = () =>
        (async () => {
          logSup(
            `Executing targeted restart for [${targets.join(", ")}] (force=${force}, workoutActive=${workout.active})`
          );
          const restarted = {};
          const backendTargets = targets.filter((t) => t !== "gateway");
          const hasTier1Backend = backendTargets.some((t) => WORKOUT_PROTECTED_TARGETS.has(t));
          const tier3StaggerMs = hasTier1Backend ? Math.min(750, Math.max(0, LOW_TIER_DELAY_MS)) : 0;
          if (backendTargets.length > 0) {
            const entries = await Promise.all(
              backendTargets.map(async (svcName) => {
                const ctrl = workerControllers.get(svcName);
                if (!ctrl) return null;
                const delay = TIER3_TARGETS.includes(svcName) ? tier3StaggerMs : 0;
                const resInfo = await ctrl.restartControlled(delay);
                return [svcName, resInfo];
              })
            );
            for (const ent of entries) {
              if (ent) restarted[ent[0]] = ent[1];
            }
          }
          if (targets.includes("gateway")) {
            const gwCtrl = workerControllers.get("gateway");
            if (gwCtrl) {
              restarted.gateway = await gwCtrl.restartControlled(0);
            }
          }
          return restarted;
        })();

      const nextTask = controlQueue.then(runRestartBatch, runRestartBatch);
      controlQueue = nextTask.catch(() => {});
      const restarted = await nextTask;

      sendJson(res, 200, {
        ok: true,
        supervisorPid: process.pid,
        targets,
        force,
        workout,
        restarted,
      });
      return;
    }

    if (pathname === "/internal/supervisor/shutdown" && req.method === "POST") {
      const body = await readJsonBody(req);
      const force = Boolean(body?.force);
      const stopLauncher = body?.stopLauncher !== false;
      const reason = String(body?.reason || (stopLauncher ? "cli_stop" : "cli_reload"));

      const workout = await detectWorkoutActivity();
      if (workout.active && !force) {
        const msg =
          `Refusing to ${stopLauncher ? "stop" : "reload"} Armory supervisor while workout/recording is active ` +
          `(${workout.reasons.join("; ")}). Pass -Force to override.`;
        logSup(`BLOCKED supervisor ${stopLauncher ? "stop" : "reload"}: ${msg}`);
        sendJson(res, 409, {
          ok: false,
          blockedByWorkout: true,
          workout,
          error: msg,
        });
        return;
      }

      sendJson(res, 200, {
        ok: true,
        supervisorPid: process.pid,
        stopping: true,
        stopLauncher,
        reason,
      });
      setTimeout(() => {
        shutdownAllGraceful(reason, stopLauncher ? 0 : EX_RELOAD, stopLauncher).catch(() => {
          shutdownAllSync(reason, stopLauncher ? 0 : EX_RELOAD);
        });
      }, 60);
      return;
    }

    sendJson(res, 404, { ok: false, error: "Not found" });
  } catch (err) {
    sendJson(res, 400, { ok: false, error: err?.message || String(err) });
  }
});

process.on("SIGINT", () => {
  shutdownAllGraceful("SIGINT", 0, false).catch(() => shutdownAllSync("SIGINT", 0));
});
process.on("SIGTERM", () => {
  shutdownAllGraceful("SIGTERM", 0, false).catch(() => shutdownAllSync("SIGTERM", 0));
});
process.on("SIGBREAK", () => {
  shutdownAllGraceful("SIGBREAK", 0, false).catch(() => shutdownAllSync("SIGBREAK", 0));
});
process.on("unhandledRejection", (reason) => {
  logSup(`Unhandled promise rejection: ${reason?.stack || reason}`);
});
process.on("uncaughtException", (err) => {
  logSup(`FATAL uncaughtException: ${err?.stack || err}`);
  shutdownAllSync("uncaughtException", 1);
});

controlServer.on("error", async (err) => {
  if (err && err.code === "EADDRINUSE" && REQUESTED_CONTROL_PORT > 0) {
    const probe = await loopbackHttpJson(
      REQUESTED_CONTROL_PORT,
      "GET",
      "/internal/supervisor/status",
      null,
      1500
    );
    if (probe.status === 200 && probe.data?.service === "supervisor") {
      logSup(
        `Supervisor already active on 127.0.0.1:${REQUESTED_CONTROL_PORT} (pid=${probe.data.supervisorPid}); exiting duplicate launch cleanly.`
      );
      process.exit(EX_ALREADY_RUNNING);
      return;
    }
  }
  logSup(`Fatal control server listen error on 127.0.0.1:${REQUESTED_CONTROL_PORT}: ${err?.message || err}`);
  process.exit(1);
});

// Atomic kernel-level single-instance bind BEFORE writing supervisor.pid or spawning any hardware worker
controlServer.listen({ host: "127.0.0.1", port: REQUESTED_CONTROL_PORT, exclusive: true }, () => {
  const addr = controlServer.address();
  if (addr && typeof addr === "object" && addr.port) {
    boundControlPort = addr.port;
  }
  fs.writeFileSync(PID_FILE, String(process.pid), "utf8");
  persistSupervisorState();
  logSup(
    `Armory Supervisor starting (pid=${process.pid}, control=127.0.0.1:${boundControlPort}, root=${CAM_ROOT})`
  );
  for (const spec of WORKER_SPECS) {
    if (spec.name === "gateway") {
      superviseWorker(spec, { deferLaunch: true });
    } else {
      superviseWorker(spec);
    }
  }
  waitForColdStartBackendsAndLaunchGateway().catch((err) => {
    logSup(`Gateway cold-start waiter error: ${err?.message || err}`);
    workerControllers.get("gateway")?.launch();
  });
  healthWatchdogTimer = setInterval(() => {
    runHealthWatchdogTick();
  }, HEALTH_WATCHDOG_INTERVAL_MS);
  healthWatchdogTimer.unref?.();
});
