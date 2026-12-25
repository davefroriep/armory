$ErrorActionPreference = 'Stop'
try { [System.Diagnostics.Process]::GetCurrentProcess().PriorityClass = 'High' } catch {}
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$nodeExe = 'C:\Program Files\nodejs\node.exe'
if (-not (Test-Path $nodeExe)) { $nodeExe = 'node' }

$py = 'C:\Python314\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
if (-not $env:ARMORY_PYTHON_BIN) { $env:ARMORY_PYTHON_BIN = $py }
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

$ffBin = 'C:\Users\davef\Tools\ffmpeg\bin'
if (Test-Path $ffBin) {
  $env:PATH = "$ffBin;$env:PATH"
  if (-not $env:ARMORY_CAM_FFMPEG) { $env:ARMORY_CAM_FFMPEG = Join-Path $ffBin 'ffmpeg.exe' }
  if (-not $env:ARMORY_CAM_FFPROBE) { $env:ARMORY_CAM_FFPROBE = Join-Path $ffBin 'ffprobe.exe' }
}

$logRoot = if ($env:ARMORY_CAM_ROOT) { $env:ARMORY_CAM_ROOT } else { 'S:\ArmoryCam' }

# Wait up to 60s on cold boot for S:\ drive / ArmoryCam root mount before acquiring mutex & entering supervisor loop
$mountDeadline = (Get-Date).AddSeconds(60)
while (-not (Test-Path $logRoot) -and (Get-Date) -lt $mountDeadline) {
  Start-Sleep -Seconds 2
}

$logsDir = Join-Path $logRoot 'logs'
New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

# Atomic OS-level named Win32 mutex scoped to ARMORY_CAM_ROOT (zero TOCTOU race on simultaneous launches)
$normRoot = [System.IO.Path]::GetFullPath($logRoot).TrimEnd('\', '/').ToLowerInvariant()
$sha = [System.Security.Cryptography.SHA256]::Create()
try {
  $hashBytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($normRoot))
  $rootHash = ([System.BitConverter]::ToString($hashBytes).Replace('-', '')).Substring(0, 16)
} finally {
  $sha.Dispose()
}

$mutexName = "Local\ArmoryCamLauncher_$rootHash"
$launcherMutex = New-Object System.Threading.Mutex($false, $mutexName)
$ownsMutex = $false
try {
  $ownsMutex = $launcherMutex.WaitOne(0, $false)
} catch [System.Threading.AbandonedMutexException] {
  # Previous PowerShell host crashed or was hard-killed; acquire abandoned kernel mutex cleanly
  $ownsMutex = $true
}

if (-not $ownsMutex) {
  $launcherMutex.Dispose()
  exit 0
}

$supScript = Join-Path $scriptDir 'armory_supervisor.mjs'
$supOut = Join-Path $logsDir 'supervisor_launcher.log'
$supLog = Join-Path $logsDir 'supervisor.log'
$stopFlagPath = Join-Path $logsDir 'supervisor.stop'
$supPort = if ($env:ARMORY_SUPERVISOR_PORT) { [int]$env:ARMORY_SUPERVISOR_PORT } else { 8771 }

function Write-LauncherLog([string]$Message) {
  $line = "$([DateTime]::UtcNow.ToString('o')) [LAUNCHER] $Message"
  try { Add-Content -Path $supOut -Value $line -Encoding UTF8 } catch {}
  try { Add-Content -Path $supLog -Value $line -Encoding UTF8 } catch {}
}

function Test-ExternalSupervisorHealthy([int]$Port) {
  if ($Port -le 0) { return $false }
  try {
    $req = [System.Net.WebRequest]::Create("http://127.0.0.1:$Port/internal/supervisor/status")
    $req.Method = 'GET'
    $req.Timeout = 1500
    $resp = $req.GetResponse()
    try {
      $sr = New-Object System.IO.StreamReader($resp.GetResponseStream())
      $body = $sr.ReadToEnd()
      $sr.Close()
      return ($body -match '"service"\s*:\s*"supervisor"')
    } finally {
      $resp.Close()
    }
  } catch {
    return $false
  }
}

try {
  # Clear any stale stop flag from a prior shutdown before starting fresh supervision
  if (Test-Path $stopFlagPath) {
    Remove-Item -Force $stopFlagPath -ErrorAction SilentlyContinue
  }

  $ErrorActionPreference = 'Continue'
  $backoffSec = 2
  Write-LauncherLog "Supervisor crash-recovery loop armed (launcherPid=$PID, mutex=$mutexName, root=$logRoot)"

  while ($true) {
    try {
      if ((Test-Path $supOut) -and ((Get-Item $supOut).Length -gt 5242880)) {
        $prevOut = "$supOut.prev"
        if (Test-Path $prevOut) { Remove-Item -Force $prevOut -ErrorAction SilentlyContinue }
        Move-Item -Force $supOut $prevOut -ErrorAction SilentlyContinue
      }
    } catch {}

    $startTime = Get-Date
    $rc = 0
    try {
      & $nodeExe $supScript *>> $supOut
      $rc = if ($null -ne $LASTEXITCODE) { [int]$LASTEXITCODE } else { 0 }
    } catch {
      $rc = if ($LASTEXITCODE) { [int]$LASTEXITCODE } else { 1 }
    }

    # 1. Explicit administrative stop flag -> exit loop cleanly
    if (Test-Path $stopFlagPath) {
      Write-LauncherLog "Explicit stop flag detected (code=$rc); exiting supervisor loop cleanly."
      Remove-Item -Force $stopFlagPath -ErrorAction SilentlyContinue
      break
    }

    # 2. Explicit supervisor reload (EX_RELOAD = 75) -> respawn immediately with 0s delay
    if ($rc -eq 75) {
      $backoffSec = 2
      Write-LauncherLog "Supervisor requested reload (code=75); respawning immediately..."
      continue
    }

    # 3. Duplicate external supervisor already owns control port (EX_ALREADY_RUNNING = 78)
    if ($rc -eq 78 -and (Test-ExternalSupervisorHealthy -Port $supPort)) {
      Write-LauncherLog "External supervisor already healthy on 127.0.0.1:$supPort (code=78); exiting duplicate launcher."
      break
    }

    # 4. Unexpected crash or kill -> exponential backoff & automatic self-heal
    $uptimeSec = [Math]::Round(((Get-Date) - $startTime).TotalSeconds, 1)
    if ($uptimeSec -ge 60) { $backoffSec = 2 }

    Write-LauncherLog "armory_supervisor.mjs exited unexpectedly (code=$rc, uptime=${uptimeSec}s); restarting in ${backoffSec}s..."

    $sleepTicks = [Math]::Max(1, [int]($backoffSec * 4))
    $stoppedDuringSleep = $false
    for ($i = 0; $i -lt $sleepTicks; $i++) {
      Start-Sleep -Milliseconds 250
      if (Test-Path $stopFlagPath) {
        $stoppedDuringSleep = $true
        break
      }
    }
    if ($stoppedDuringSleep) {
      Write-LauncherLog "Explicit stop flag detected during backoff; exiting supervisor loop cleanly."
      Remove-Item -Force $stopFlagPath -ErrorAction SilentlyContinue
      break
    }

    $backoffSec = [Math]::Min(30, $backoffSec * 2)
  }
} finally {
  if ($ownsMutex -and $null -ne $launcherMutex) {
    try { $launcherMutex.ReleaseMutex() } catch {}
    try { $launcherMutex.Dispose() } catch {}
  }
}
exit 0
