<#
.SYNOPSIS
  Canonical per-service and cluster control CLI for ArmoryCamDVR (:8766 gateway + 7 discrete loopback services).

.DESCRIPTION
  Safely restarts one or more discrete Armory services (voice, clips, recorder, hub, legacy, photo_vault, shares, gateway, tier3, all)
  via armory_supervisor.mjs (:8771) without indiscriminate process kills.
  Enforces a workout-active safety guard: refuses to bounce Tier-1 workout-critical targets (gateway, voice, recorder, clips, hub, all)
  during an active workout or recording unless -Force is passed, while allowing Tier-3 targets (photo_vault, legacy, shares, tier3)
  to restart anytime with zero interruption to voice, RTSP FFmpeg capture, or wallboard state.

.EXAMPLE
  .\scripts\restart_dvr.ps1 clips
  .\scripts\restart_dvr.ps1 clips,hub
  .\scripts\restart_dvr.ps1 photo_vault
  .\scripts\restart_dvr.ps1 all
  .\scripts\restart_dvr.ps1 clips -Force
  .\scripts\restart_dvr.ps1 -Status
  .\scripts\restart_dvr.ps1 -Stop
#>
[CmdletBinding()]
param(
  [Parameter(Position = 0)]
  [string[]]$Service = @('all'),
  [switch]$Force,
  [switch]$ReloadSupervisor,
  [switch]$Status,
  [switch]$Stop,
  [switch]$Start,
  [int]$TimeoutSec = 35,
  [string]$CamRoot = '',
  [int]$SupervisorPort = 0,
  [int]$GatewayPort = 0
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$camServerDir = Join-Path $repoRoot 'server\armory_cam'
$vbsLauncher = Join-Path $camServerDir 'start_armory_cam_hidden.vbs'
$ps1Launcher = Join-Path $camServerDir 'start_armory_cam.ps1'

$effRoot = if ($CamRoot) { $CamRoot } elseif ($env:ARMORY_CAM_ROOT) { $env:ARMORY_CAM_ROOT } else { 'S:\ArmoryCam' }
$stateFile = Join-Path $effRoot 'logs\supervisor_state.json'
$stopFlagPath = Join-Path $effRoot 'logs\supervisor.stop'

$stateControlPort = 0
if (Test-Path $stateFile) {
  try {
    $stObj = Get-Content $stateFile -Raw | ConvertFrom-Json
    if ($stObj.controlPort) { $stateControlPort = [int]$stObj.controlPort }
  } catch {}
}

$effSupPort = if ($SupervisorPort -gt 0) {
  $SupervisorPort
} elseif ($env:ARMORY_SUPERVISOR_PORT) {
  [int]$env:ARMORY_SUPERVISOR_PORT
} elseif ($stateControlPort -gt 0) {
  $stateControlPort
} else {
  8771
}

$effGwPort = if ($GatewayPort -gt 0) {
  $GatewayPort
} elseif ($env:ARMORY_GATEWAY_PORT) {
  [int]$env:ARMORY_GATEWAY_PORT
} else {
  8766
}

function Get-LauncherMutexName([string]$RootPath) {
  $normRoot = [System.IO.Path]::GetFullPath($RootPath).TrimEnd('\', '/').ToLowerInvariant()
  $sha = [System.Security.Cryptography.SHA256]::Create()
  try {
    $hashBytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($normRoot))
    $rootHash = ([System.BitConverter]::ToString($hashBytes).Replace('-', '')).Substring(0, 16)
  } finally {
    $sha.Dispose()
  }
  return "Local\ArmoryCamLauncher_$rootHash"
}

function Test-LauncherMutexHeld([string]$RootPath) {
  $mName = Get-LauncherMutexName -RootPath $RootPath
  $mtx = New-Object System.Threading.Mutex($false, $mName)
  $acquired = $false
  try {
    try {
      $acquired = $mtx.WaitOne(0, $false)
    } catch [System.Threading.AbandonedMutexException] {
      $acquired = $true
    }
    return (-not $acquired)
  } finally {
    if ($acquired) {
      try { $mtx.ReleaseMutex() } catch {}
    }
    try { $mtx.Dispose() } catch {}
  }
}

function Test-DiskWorkoutActive([string]$RootPath) {
  $nowMs = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
  $maxAgeMs = 7200 * 1000
  $sessFile = Join-Path $RootPath 'active_session.json'
  if (Test-Path $sessFile) {
    try {
      $doc = Get-Content $sessFile -Raw | ConvertFrom-Json
      if ($doc -and $doc.recording) {
        $upd = if ($doc.updatedAtMs) { [int64]$doc.updatedAtMs } elseif ($doc.startedAtMs) { [int64]$doc.startedAtMs } else { 0 }
        if ($upd -le 0 -or ($nowMs - $upd) -le $maxAgeMs) {
          return "disk:active_session($($doc.sessionId))"
        }
      }
    } catch {}
  }
  $rtFile = Join-Path $RootPath 'workout_runtime.json'
  if (Test-Path $rtFile) {
    try {
      $doc = Get-Content $rtFile -Raw | ConvertFrom-Json
      if ($doc -and ($doc.workoutActive -or $doc.recording)) {
        $upd = if ($doc.updatedAtMs) { [int64]$doc.updatedAtMs } else { 0 }
        if ($upd -gt 0 -and ($nowMs - $upd) -le $maxAgeMs) {
          return "disk:workout_runtime($($doc.mode))"
        }
      }
    } catch {}
  }
  return ''
}

function Invoke-LoopbackJson {
  param(
    [int]$Port,
    [string]$Method,
    [string]$Path,
    [object]$Body = $null,
    [int]$TimeoutMs = 5000
  )
  try {
    $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:$Port$Path")
    $req.Method = $Method
    $req.Timeout = $TimeoutMs
    $req.ReadWriteTimeout = $TimeoutMs
    $req.Accept = 'application/json'
    if ($null -ne $Body) {
      $jsonBytes = [System.Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 6 -Compress))
      $req.ContentType = 'application/json; charset=utf-8'
      $req.ContentLength = $jsonBytes.Length
      $reqStream = $req.GetRequestStream()
      $reqStream.Write($jsonBytes, 0, $jsonBytes.Length)
      $reqStream.Close()
    }
    $resp = [System.Net.HttpWebResponse]$req.GetResponse()
    try {
      $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
      $raw = $sr.ReadToEnd()
      $sr.Close()
      $parsed = if ($raw) { $raw | ConvertFrom-Json } else { $null }
      return [PSCustomObject]@{ Status = [int]$resp.StatusCode; Data = $parsed; Raw = $raw; Error = $null }
    } finally {
      $resp.Close()
    }
  } catch [System.Net.WebException] {
    $webResp = [System.Net.HttpWebResponse]$_.Exception.Response
    if ($null -ne $webResp) {
      try {
        $sr = New-Object System.IO.StreamReader($webResp.GetResponseStream(), [System.Text.Encoding]::UTF8)
        $raw = $sr.ReadToEnd()
        $sr.Close()
        $parsed = $null
        try { if ($raw) { $parsed = $raw | ConvertFrom-Json } } catch {}
        return [PSCustomObject]@{ Status = [int]$webResp.StatusCode; Data = $parsed; Raw = $raw; Error = $_.Exception.Message }
      } finally {
        $webResp.Close()
      }
    }
    return [PSCustomObject]@{ Status = 0; Data = $null; Raw = ''; Error = $_.Exception.Message }
  } catch {
    return [PSCustomObject]@{ Status = 0; Data = $null; Raw = ''; Error = $_.Exception.Message }
  }
}

function Start-DvrLauncherDetached {
  $isDefaultEnv = (
    ([System.IO.Path]::GetFullPath($effRoot).TrimEnd('\').ToLowerInvariant() -eq 's:\armorycam') -and
    ($effSupPort -eq 8771) -and
    ($effGwPort -eq 8766) -and
    (-not $CamRoot) -and
    ($SupervisorPort -le 0) -and
    ($GatewayPort -le 0)
  )
  if ($isDefaultEnv) {
    # Launch via Windows Task Scheduler ('ArmoryCamDVR') first so the daemon tree lives outside
    # ephemeral caller Job Objects (e.g. remote/AI shell sandboxes with KILL_ON_JOB_CLOSE).
    try {
      $task = Get-ScheduledTask -TaskName 'ArmoryCamDVR' -ErrorAction SilentlyContinue
      if ($null -ne $task) {
        Start-ScheduledTask -TaskName 'ArmoryCamDVR' -ErrorAction Stop
        return
      }
    } catch {
      try {
        & schtasks.exe /Run /TN 'ArmoryCamDVR' 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return }
      } catch {}
    }
    if (Test-Path $vbsLauncher) {
      Start-Process -FilePath 'wscript.exe' -ArgumentList "//B `"$vbsLauncher`"" -WindowStyle Hidden | Out-Null
      return
    }
  }
  $pwshExe = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { (Get-Command pwsh.exe).Source } else { 'powershell.exe' }
  $prevRoot = $env:ARMORY_CAM_ROOT
  $prevSup = $env:ARMORY_SUPERVISOR_PORT
  $prevGw = $env:ARMORY_GATEWAY_PORT
  try {
    $env:ARMORY_CAM_ROOT = $effRoot
    $env:ARMORY_SUPERVISOR_PORT = [string]$effSupPort
    $env:ARMORY_GATEWAY_PORT = [string]$effGwPort
    Start-Process -FilePath $pwshExe -ArgumentList "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ps1Launcher`"" -WindowStyle Hidden | Out-Null
  } finally {
    $env:ARMORY_CAM_ROOT = $prevRoot
    $env:ARMORY_SUPERVISOR_PORT = $prevSup
    $env:ARMORY_GATEWAY_PORT = $prevGw
  }
}

function Wait-ClusterReady {
  param(
    [string[]]$ExpectedServices = @(),
    [hashtable]$OldPids = @{},
    [int]$WaitSec = 35
  )
  $deadline = (Get-Date).AddSeconds([Math]::Max(5, $WaitSec))
  $lastHealth = $null
  while ((Get-Date) -lt $deadline) {
    $hRes = Invoke-LoopbackJson -Port $effGwPort -Method 'GET' -Path '/api/services/health' -TimeoutMs 2500
    if ($null -ne $hRes.Data -and $null -ne $hRes.Data.services) {
      $lastHealth = $hRes.Data
      $allReady = [bool]$lastHealth.workoutCriticalHealthy
      if ($ExpectedServices.Count -eq 0) {
        foreach ($prop in $lastHealth.services.PSObject.Properties) {
          $sVal = $prop.Value
          $isDisabled = ($null -ne $sVal.supervisor -and $sVal.supervisor.status -eq 'disabled')
          if ((-not $isDisabled) -and (-not $sVal.up)) {
            $allReady = $false
            break
          }
        }
      } else {
        foreach ($svc in $ExpectedServices) {
          if ($svc -eq 'gateway') {
            if ($OldPids.ContainsKey('gateway') -and $OldPids['gateway'] -gt 0 -and ([int]$lastHealth.gatewayPid -eq [int]$OldPids['gateway'])) {
              $allReady = $false
              break
            }
            continue
          }
          $svcProp = $lastHealth.services.$svc
          if ($null -eq $svcProp -or (-not $svcProp.up)) {
            $allReady = $false
            break
          }
          $curPid = if ($svcProp.detail -and $svcProp.detail.pid) { [int]$svcProp.detail.pid } else { 0 }
          if ($OldPids.ContainsKey($svc) -and $OldPids[$svc] -gt 0 -and $curPid -eq [int]$OldPids[$svc]) {
            $allReady = $false
            break
          }
        }
      }
      if ($allReady) { return $lastHealth }
    }
    Start-Sleep -Milliseconds 250
  }
  throw "Timed out after ${WaitSec}s waiting for Armory services readiness on 127.0.0.1:$effGwPort. Last health: $($lastHealth | ConvertTo-Json -Depth 5 -Compress)"
}

function Write-ClusterTable {
  param([object]$SupData, [object]$HealthData)
  $supPid = if ($SupData -and $SupData.supervisorPid) { $SupData.supervisorPid } elseif ($HealthData) { $HealthData.supervisorPid } else { $null }
  $wkActive = if ($SupData -and $SupData.workout) { [bool]$SupData.workout.active } else { $false }
  $wkReasons = if ($SupData -and $SupData.workout -and $SupData.workout.reasons) { ($SupData.workout.reasons -join ', ') } else { 'none' }
  Write-Host ("ArmoryCamDVR Supervisor PID={0} (127.0.0.1:{1}) | Gateway PID={2} (:{3}) | WorkoutActive={4} ({5})" -f `
    $supPid, $effSupPort, $HealthData.gatewayPid, $effGwPort, $wkActive, $wkReasons)

  $rows = @()
  foreach ($prop in $HealthData.services.PSObject.Properties) {
    $sName = $prop.Name
    $sVal = $prop.Value
    $sPid = if ($sVal.detail -and $sVal.detail.pid) { $sVal.detail.pid } else { '-' }
    $crashes = if ($sVal.supervisor -and $null -ne $sVal.supervisor.restarts) { $sVal.supervisor.restarts } else { 0 }
    $adm = if ($sVal.supervisor -and $null -ne $sVal.supervisor.adminRestarts) { $sVal.supervisor.adminRestarts } else { 0 }
    $rows += [PSCustomObject]@{
      Service       = $sName
      Port          = $sVal.port
      PID           = $sPid
      Up            = [bool]$sVal.up
      Critical      = [bool]$sVal.critical
      LatencyMs     = $sVal.latencyMs
      CrashRestarts = $crashes
      AdminRestarts = $adm
    }
  }
  $rows | Sort-Object Port | Format-Table -AutoSize | Out-String | ForEach-Object { Write-Host $_.TrimEnd() }
}

# --- Mode 1: Read-only status ---
if ($Status) {
  $supRes = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 2000
  $hRes = Invoke-LoopbackJson -Port $effGwPort -Method 'GET' -Path '/api/services/health' -TimeoutMs 3000
  if ($null -eq $hRes.Data) {
    Write-Host "ArmoryCamDVR is OFFLINE (supervisor=$effSupPort status=$($supRes.Status), gateway=$effGwPort status=$($hRes.Status))"
    exit 1
  }
  Write-ClusterTable -SupData $supRes.Data -HealthData $hRes.Data
  exit $(if ($hRes.Data.workoutCriticalHealthy) { 0 } else { 1 })
}

# --- Mode 2: Explicit clean cluster stop ---
if ($Stop) {
  $supRes = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 1500
  $launcherHeld = Test-LauncherMutexHeld -RootPath $effRoot
  if ($supRes.Status -eq 0 -and (-not $launcherHeld)) {
    Remove-Item -Force $stopFlagPath -ErrorAction SilentlyContinue
    Write-Host "ArmoryCamDVR supervisor already stopped on 127.0.0.1:$effSupPort."
    exit 0
  }
  if ($supRes.Status -eq 0 -and $launcherHeld) {
    $diskWk = Test-DiskWorkoutActive -RootPath $effRoot
    if ($diskWk -and (-not $Force)) {
      [Console]::Error.WriteLine("[BLOCKED] Refusing to stop Armory launcher while workout/recording is active ($diskWk). Pass -Force to override.")
      exit 2
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $stopFlagPath) | Out-Null
    Set-Content -Path $stopFlagPath -Value '{"reason":"cli_stop_backoff"}' -Encoding UTF8
  } else {
    $stopRes = Invoke-LoopbackJson -Port $effSupPort -Method 'POST' -Path '/internal/supervisor/shutdown' -Body @{
      stopLauncher = $true
      force        = [bool]$Force
      reason       = 'restart_dvr_stop'
    } -TimeoutMs 12000
    if ($stopRes.Status -eq 409) {
      $msg = if ($stopRes.Data -and $stopRes.Data.error) { $stopRes.Data.error } else { 'Blocked by active workout.' }
      [Console]::Error.WriteLine("[BLOCKED] $msg")
      exit 2
    }
    if ($stopRes.Status -ne 200) {
      throw "Supervisor shutdown failed (HTTP $($stopRes.Status)): $($stopRes.Raw)"
    }
  }
  $deadline = (Get-Date).AddSeconds([Math]::Max(5, $TimeoutSec))
  while ((Get-Date) -lt $deadline) {
    $p1 = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 600
    if ($p1.Status -eq 200) {
      $null = Invoke-LoopbackJson -Port $effSupPort -Method 'POST' -Path '/internal/supervisor/shutdown' -Body @{
        stopLauncher = $true
        force        = [bool]$Force
        reason       = 'restart_dvr_stop_midboot'
      } -TimeoutMs 5000
    }
    $p2 = Invoke-LoopbackJson -Port $effGwPort -Method 'GET' -Path '/api/services/health' -TimeoutMs 600
    $stillHeld = Test-LauncherMutexHeld -RootPath $effRoot
    if ($p1.Status -eq 0 -and $p2.Status -eq 0 -and (-not $stillHeld)) {
      Remove-Item -Force $stopFlagPath -ErrorAction SilentlyContinue
      Write-Host "[OK] ArmoryCamDVR cluster and launcher stopped cleanly."
      exit 0
    }
    Start-Sleep -Milliseconds 250
  }
  throw "Timed out waiting for ArmoryCamDVR cluster to stop."
}

# --- Mode 3: Cold start (or ensure running when currently offline) ---
$supStatus = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 1500
if ($Start -or $supStatus.Status -eq 0) {
  if ($Start -and $supStatus.Status -eq 200) {
    $readyHealth = Wait-ClusterReady -WaitSec $TimeoutSec
    Write-ClusterTable -SupData $supStatus.Data -HealthData $readyHealth
    exit 0
  }
  Write-Host "Starting ArmoryCamDVR supervisor launcher (root=$effRoot, control=127.0.0.1:$effSupPort, gateway=:$effGwPort)..."
  Start-DvrLauncherDetached
  $readyHealth = Wait-ClusterReady -WaitSec $TimeoutSec
  $supAfter = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 1500
  Write-ClusterTable -SupData $supAfter.Data -HealthData $readyHealth
  exit 0
}

# --- Mode 4: Full supervisor reload (-ReloadSupervisor) ---
$t0 = Get-Date
$beforeHealthRes = Invoke-LoopbackJson -Port $effGwPort -Method 'GET' -Path '/api/services/health' -TimeoutMs 2500
$oldPids = @{}
if ($null -ne $beforeHealthRes.Data) {
  if ($beforeHealthRes.Data.gatewayPid) { $oldPids['gateway'] = [int]$beforeHealthRes.Data.gatewayPid }
  if ($null -ne $beforeHealthRes.Data.services) {
    foreach ($prop in $beforeHealthRes.Data.services.PSObject.Properties) {
      if ($prop.Value.detail -and $prop.Value.detail.pid) {
        $oldPids[$prop.Name] = [int]$prop.Value.detail.pid
      }
    }
  }
}

if ($ReloadSupervisor) {
  $oldSupPid = [int]$supStatus.Data.supervisorPid
  $relRes = Invoke-LoopbackJson -Port $effSupPort -Method 'POST' -Path '/internal/supervisor/shutdown' -Body @{
    stopLauncher = $false
    force        = [bool]$Force
    reason       = 'restart_dvr_reload_supervisor'
  } -TimeoutMs 8000
  if ($relRes.Status -eq 409) {
    $msg = if ($relRes.Data -and $relRes.Data.error) { $relRes.Data.error } else { 'Blocked by active workout.' }
    [Console]::Error.WriteLine("[BLOCKED] $msg")
    exit 2
  }
  if ($relRes.Status -ne 200) {
    throw "Supervisor reload failed (HTTP $($relRes.Status)): $($relRes.Raw)"
  }
  # Wait up to 3.5s for start_armory_cam.ps1 loop to auto-respawn supervisor; if standalone, launch detached
  $respawned = $false
  $supWait = (Get-Date).AddSeconds(3.5)
  while ((Get-Date) -lt $supWait) {
    Start-Sleep -Milliseconds 250
    $chk = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 800
    if ($chk.Status -eq 200 -and [int]$chk.Data.supervisorPid -ne $oldSupPid) {
      $respawned = $true
      break
    }
  }
  if (-not $respawned) {
    Start-DvrLauncherDetached
  }
  $readyHealth = Wait-ClusterReady -ExpectedServices @($oldPids.Keys) -OldPids $oldPids -WaitSec $TimeoutSec
  $elapsed = [Math]::Round(((Get-Date) - $t0).TotalSeconds, 2)
  $supAfter = Invoke-LoopbackJson -Port $effSupPort -Method 'GET' -Path '/internal/supervisor/status' -TimeoutMs 1500
  Write-Host "[OK] Reloaded supervisor (pid $oldSupPid -> $($supAfter.Data.supervisorPid)) and all services in ${elapsed}s."
  Write-ClusterTable -SupData $supAfter.Data -HealthData $readyHealth
  exit 0
}

# --- Mode 5: Targeted per-service (or 'all' / 'tier3') restart ---
$rstTimeoutMs = [Math]::Max(30000, $TimeoutSec * 1000)
$rstRes = Invoke-LoopbackJson -Port $effSupPort -Method 'POST' -Path '/internal/supervisor/restart' -Body @{
  services = @($Service)
  force    = [bool]$Force
} -TimeoutMs $rstTimeoutMs

if ($rstRes.Status -eq 409) {
  $msg = if ($rstRes.Data -and $rstRes.Data.error) { $rstRes.Data.error } else { 'Blocked by active workout.' }
  [Console]::Error.WriteLine("[BLOCKED] $msg")
  exit 2
}
if ($rstRes.Status -ne 200 -or (-not $rstRes.Data.ok)) {
  $errTxt = if ($rstRes.Data -and $rstRes.Data.error) { $rstRes.Data.error } else { $rstRes.Raw }
  [Console]::Error.WriteLine("[ERROR] Restart failed (HTTP $($rstRes.Status)): $errTxt")
  exit 1
}

$targets = @($rstRes.Data.targets)
$targetOldPids = @{}
foreach ($t in $targets) {
  $rInfo = $rstRes.Data.restarted.$t
  if ($rInfo -and $rInfo.previousPid) {
    $targetOldPids[$t] = [int]$rInfo.previousPid
  } elseif ($oldPids.ContainsKey($t)) {
    $targetOldPids[$t] = [int]$oldPids[$t]
  }
}

$readyHealth = Wait-ClusterReady -ExpectedServices $targets -OldPids $targetOldPids -WaitSec $TimeoutSec
$elapsed = [Math]::Round(((Get-Date) - $t0).TotalSeconds, 2)

$transitions = @()
foreach ($t in $targets) {
  $prevP = if ($targetOldPids.ContainsKey($t)) { $targetOldPids[$t] } else { '-' }
  $newP = if ($t -eq 'gateway') {
    $readyHealth.gatewayPid
  } elseif ($readyHealth.services.$t -and $readyHealth.services.$t.detail) {
    $readyHealth.services.$t.detail.pid
  } else {
    '-'
  }
  $transitions += "${t} (${prevP}->${newP})"
}
Write-Host "[OK] Restarted $($transitions -join ', ') in ${elapsed}s."
exit 0
