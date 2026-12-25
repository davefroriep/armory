import { execFileSync, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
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
      : loopbackHttpJson(WORKER_PORTS.recorder, "GET", "/internal/recorder/state", null, 450),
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

function superviseWorker(spec) {
  if (disabledSet.has(spec.name)) {
    workerStates[spec.name] = { status: "disabled", tier: spec.tier };
    persistSupervisorState();
    return;
  }

  const outLogPath = path.join(LOG_DIR, `${spec.name}_stdout.log`);
  let backoffMs = 2000;
  let restarts = 0;
  let adminRestarts = 0;
  let currentChild = null;
  let retryTimer = null;
  let startupTimer = null;

  workerStates[spec.name] = {
    status: "pending",
    tier: spec.tier,
    priority: spec.priority,
    pid: null,
    restarts: 0,
    adminRestarts: 0,
    startedAt: null,
    lastExitCode: null,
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
    rotateLogIfNeeded(outLogPath);
    const outStream = fs.createWriteStream(outLogPath, { flags: "a" });
    outStream.on("error", (err) => {
      logSup(`Log stream error for ${spec.name}: ${err.message}`);
    });
    const startedMs = Date.now();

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
    workerStates[spec.name] = {
      status: "running",
      tier: spec.tier,
      priority: spec.priority,
      pid: child.pid || null,
      restarts,
      adminRestarts,
      startedAt: new Date(startedMs).toISOString(),
      lastExitCode: workerStates[spec.name]?.lastExitCode ?? null,
    };
    persistSupervisorState();
    logSup(`Started ${spec.name} (pid=${child.pid}, tier=${spec.tier}, priority=${spec.priority})`);

    child.stdout.pipe(outStream, { end: false });
    child.stderr.pipe(outStream, { end: false });

    child.on("exit", (code, signal) => {
      if (activeChildren.get(spec.name) === child) {
        activeChildren.delete(spec.name);
      }
      if (currentChild === child) {
        currentChild = null;
      }
      try {
        outStream.end();
      } catch {}
      const uptimeSec = (Date.now() - startedMs) / 1000;
      if (shuttingDown || child._intentionalStop) {
        return;
      }

      restarts += 1;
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
        startedAt: null,
        lastExitCode: code,
        lastSignal: signal,
        nextRetryMs: backoffMs,
      };
      persistSupervisorState();
      logSup(
        `Worker ${spec.name} exited (code=${code}, signal=${signal}, uptime=${uptimeSec.toFixed(1)}s); restarting in ${backoffMs}ms...`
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
      drainedCleanly = await requestWorkerPrepareShutdown(spec.name, 4000);
      await Promise.race([exitPromise, sleep(2000)]);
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

  async function restartControlled(relaunchDelayMs = 0) {
    const { previousPid, drainedCleanly } = await stopControlled("targeted_restart");
    if (relaunchDelayMs > 0 && !shuttingDown) {
      await sleep(relaunchDelayMs);
    }
    backoffMs = 2000;
    adminRestarts += 1;
    const newChild = launch();
    return {
      service: spec.name,
      previousPid,
      newPid: newChild?.pid || null,
      drainedCleanly,
      adminRestarts,
    };
  }

  workerControllers.set(spec.name, {
    spec,
    stopControlled,
    restartControlled,
  });

  if (spec.delayMs > 0) {
    startupTimer = setTimeout(launch, spec.delayMs);
  } else {
    launch();
  }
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
    superviseWorker(spec);
  }
});
