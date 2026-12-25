$ErrorActionPreference = 'Stop'
try { [System.Diagnostics.Process]::GetCurrentProcess().PriorityClass = 'High' } catch {}
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$nodeExe = 'C:\Program Files\nodejs\node.exe'
if (-not (Test-Path $nodeExe)) { $nodeExe = 'node' }

$py = 'C:\Python314\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
$env:ARMORY_PYTHON_BIN = $py
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

$ffBin = 'C:\Users\davef\Tools\ffmpeg\bin'
if (Test-Path $ffBin) {
  $env:PATH = "$ffBin;$env:PATH"
  $env:ARMORY_CAM_FFMPEG = Join-Path $ffBin 'ffmpeg.exe'
  $env:ARMORY_CAM_FFPROBE = Join-Path $ffBin 'ffprobe.exe'
}

$logRoot = if ($env:ARMORY_CAM_ROOT) { $env:ARMORY_CAM_ROOT } else { 'S:\ArmoryCam' }

# Wait up to 60s on cold boot for S:\ drive / ArmoryCam root mount before launching supervisor
$mountDeadline = (Get-Date).AddSeconds(60)
while (-not (Test-Path $logRoot) -and (Get-Date) -lt $mountDeadline) {
  Start-Sleep -Seconds 2
}

$logsDir = Join-Path $logRoot 'logs'
New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

# Fast pre-flight single-instance check before spawning Node supervisor
$pidFile = Join-Path $logsDir 'supervisor.pid'
if (Test-Path $pidFile) {
  try {
    $existingPid = [int](Get-Content $pidFile -Raw).Trim()
    if ($existingPid -gt 0) {
      $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$existingPid" -ErrorAction SilentlyContinue
      if ($proc -and $proc.CommandLine -match 'armory_supervisor\.mjs') {
        exit 0
      }
    }
  } catch {}
}

$supScript = Join-Path $scriptDir 'armory_supervisor.mjs'
$supOut = Join-Path $logsDir 'supervisor_launcher.log'
$ErrorActionPreference = 'Continue'
& $nodeExe $supScript *>> $supOut
exit $LASTEXITCODE
