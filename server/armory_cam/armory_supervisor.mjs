import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CAM_ROOT = process.env.ARMORY_CAM_ROOT || "S:\\ArmoryCam";
const LOG_DIR = path.join(CAM_ROOT, "logs");
const PID_FILE = path.join(LOG_DIR, "supervisor.pid");
const STATE_FILE = path.join(LOG_DIR, "supervisor_state.json");
const SUP_LOG = path.join(LOG_DIR, "supervisor.log");
const MAX_LOG_BYTES = 5 * 1024 * 1024;
const LOW_TIER_DELAY_MS = Number(process.env.ARMORY_LOW_TIER_DELAY_MS ?? 2500);

const PYTHON_BIN =
  process.env.ARMORY_PYTHON_BIN ||
  (fs.existsSync("C:\\Python314\\python.exe") ? "C:\\Python314\\python.exe" : "python");
const FFMPEG_DIR = "C:\\Users\\davef\\Tools\\ffmpeg\\bin";

fs.mkdirSync(LOG_DIR, { recursive: true });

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

function isSupervisorPidAlive(pid) {
  if (!pid || pid === process.pid) return false;
  try {
    process.kill(pid, 0);
  } catch {
    return false;
  }
  if (process.platform !== "win32") return true;
  try {
    const out = execFileSync(
      "powershell.exe",
      [
        "-NoProfile",
        "-Command",
        `(Get-CimInstance Win32_Process -Filter "ProcessId=${pid}" -ErrorAction SilentlyContinue).CommandLine`,
      ],
      { encoding: "utf8", windowsHide: true, timeout: 4000 }
    );
    return /armory_supervisor\.mjs/i.test(out || "");
  } catch {
    return false;
  }
}

// Single-instance guard so logon + manual trigger never double-spawn hardware services
try {
  if (fs.existsSync(PID_FILE)) {
    const existingPid = Number(fs.readFileSync(PID_FILE, "utf8").trim());
    if (isSupervisorPidAlive(existingPid)) {
      logSup(`Supervisor already active (pid=${existingPid}); exiting duplicate launch cleanly.`);
      process.exit(0);
    }
  }
} catch {}
fs.writeFileSync(PID_FILE, String(process.pid), "utf8");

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
    env: {},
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

const disabledSet = new Set(
  String(process.env.ARMORY_DISABLED_SERVICES || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
);

let shuttingDown = false;
const activeChildren = new Map();
const workerStates = {};

function persistSupervisorState() {
  const payload = {
    supervisorPid: process.pid,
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

function superviseWorker(spec) {
  if (disabledSet.has(spec.name)) {
    workerStates[spec.name] = { status: "disabled", tier: spec.tier };
    persistSupervisorState();
    return;
  }

  const outLogPath = path.join(LOG_DIR, `${spec.name}_stdout.log`);
  let backoffMs = 2000;
  let restarts = 0;

  workerStates[spec.name] = {
    status: "pending",
    tier: spec.tier,
    priority: spec.priority,
    pid: null,
    restarts: 0,
    startedAt: null,
    lastExitCode: null,
  };
  persistSupervisorState();

  function launch() {
    if (shuttingDown) return;
    rotateLogIfNeeded(outLogPath);
    const outStream = fs.createWriteStream(outLogPath, { flags: "a" });
    const startedMs = Date.now();

    const child = spawn(spec.cmd, spec.args, {
      cwd: __dirname,
      env: { ...baseEnv, ...spec.env, ARMORY_SUPERVISOR_PID: String(process.pid) },
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });

    activeChildren.set(spec.name, child);
    workerStates[spec.name] = {
      status: "running",
      tier: spec.tier,
      priority: spec.priority,
      pid: child.pid || null,
      restarts,
      startedAt: new Date(startedMs).toISOString(),
      lastExitCode: workerStates[spec.name]?.lastExitCode ?? null,
    };
    persistSupervisorState();
    logSup(`Started ${spec.name} (pid=${child.pid}, tier=${spec.tier}, priority=${spec.priority})`);

    child.stdout.pipe(outStream, { end: false });
    child.stderr.pipe(outStream, { end: false });

    child.on("exit", (code, signal) => {
      activeChildren.delete(spec.name);
      try {
        outStream.end();
      } catch {}
      const uptimeSec = (Date.now() - startedMs) / 1000;
      if (shuttingDown) return;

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
        startedAt: null,
        lastExitCode: code,
        lastSignal: signal,
        nextRetryMs: backoffMs,
      };
      persistSupervisorState();
      logSup(
        `Worker ${spec.name} exited (code=${code}, signal=${signal}, uptime=${uptimeSec.toFixed(1)}s); restarting in ${backoffMs}ms...`
      );
      setTimeout(launch, backoffMs);
      backoffMs = Math.min(30_000, backoffMs * 2);
    });

    child.on("error", (err) => {
      logSup(`Spawn error for ${spec.name}: ${err.message}`);
    });
  }

  if (spec.delayMs > 0) {
    setTimeout(launch, spec.delayMs);
  } else {
    launch();
  }
}

function shutdownAll(reason) {
  if (shuttingDown) return;
  shuttingDown = true;
  logSup(`Shutting down all Armory services (${reason})...`);
  for (const [name, child] of activeChildren.entries()) {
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
    logSup(`Stopped ${name} (pid=${child.pid})`);
  }
  activeChildren.clear();
  try {
    if (fs.existsSync(PID_FILE) && Number(fs.readFileSync(PID_FILE, "utf8").trim()) === process.pid) {
      fs.unlinkSync(PID_FILE);
    }
  } catch {}
  process.exit(0);
}

process.on("SIGINT", () => shutdownAll("SIGINT"));
process.on("SIGTERM", () => shutdownAll("SIGTERM"));
process.on("SIGBREAK", () => shutdownAll("SIGBREAK"));

logSup(`Armory Supervisor starting (pid=${process.pid}, root=${CAM_ROOT})`);
for (const spec of WORKER_SPECS) {
  superviseWorker(spec);
}
