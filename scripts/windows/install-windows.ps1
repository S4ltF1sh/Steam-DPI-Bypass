param(
    [int]$Port = 8899,
    [ValidateSet("python", "kotlin")]
    [string]$Engine = "python",
    [switch]$AllTraffic,
    [switch]$NoStartup
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent (Split-Path -Parent $ScriptDir)
$DomainsFile = Join-Path $RootDir "domains.txt"
$PacUrl = "http://127.0.0.1:$Port/proxy.pac"

# 1. Set Windows System Proxy AutoConfigURL (per-user, no Admin required)
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings"
Set-ItemProperty -Path $RegPath -Name "AutoConfigURL" -Value $PacUrl

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class WinInet {
    [DllImport("wininet.dll", SetLastError = true)]
    public static extern bool InternetSetOption(IntPtr hInternet, int dwOption, IntPtr lpBuffer, int dwBufferLength);
}
"@
[WinInet]::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0) | Out-Null
[WinInet]::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0) | Out-Null

Write-Host "[OK] Enabled Windows System Proxy PAC: $PacUrl" -ForegroundColor Green

# 2. Resolve runtime executable and script
$ExtraArgs = if ($AllTraffic) { " --pac-all" } else { "" }
$ExePath = $null
$ArgString = $null

if ($Engine -eq "python") {
    $PythonW = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    $Python = Get-Command python.exe -ErrorAction SilentlyContinue
    $ExePath = if ($PythonW) { $PythonW.Source } elseif ($Python) { $Python.Source } else { $null }
    $PyScript = Join-Path $RootDir "python\dpi_proxy.py"

    if ($ExePath) {
        $ArgString = "`"$PyScript`" --port $Port --domains `"$DomainsFile`"$ExtraArgs"
    }
} else {
    # kotlin-main-kts caches compiled scripts and does not notice changes in
    # @file:Import-ed files: clear it so an updated checkout is recompiled.
    foreach ($CacheRoot in @($env:LOCALAPPDATA, $env:TEMP)) {
        if ($CacheRoot) {
            Remove-Item (Join-Path $CacheRoot "main.kts.compiled.cache") -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    $Kotlinc = Get-Command kotlinc.bat -ErrorAction SilentlyContinue

    if (-not $Kotlinc) { $Kotlinc = Get-Command kotlinc -ErrorAction SilentlyContinue }

    $ExePath = if ($Kotlinc) { $Kotlinc.Source } else { $null }
    $KtScript = Join-Path $RootDir "kotlin\dpi_proxy.main.kts"

    if ($ExePath) {
        $ArgString = "-script `"$KtScript`" -- --port $Port --domains `"$DomainsFile`"$ExtraArgs"
    }
}

if ($ExePath) {
    if (-not $NoStartup) {
        $TaskName = "SteamDPIBypassProxy"
        $Action = New-ScheduledTaskAction -Execute $ExePath -Argument $ArgString -WorkingDirectory $RootDir
        $Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
        Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
        Write-Host "[OK] Registered logon startup task: $TaskName ($Engine)." -ForegroundColor Green
    }

    Start-Process -FilePath $ExePath -ArgumentList $ArgString -WorkingDirectory $RootDir -WindowStyle Hidden
    Write-Host "[OK] Started $Engine proxy in background on port $Port." -ForegroundColor Green
} else {
    Write-Host "[INFO] $Engine runtime not found on Windows." -ForegroundColor Yellow

    if ($Engine -eq "python") {
        Write-Host "       Run in WSL2: python3 python/dpi_proxy.py --port $Port$ExtraArgs" -ForegroundColor Yellow
    } else {
        Write-Host "       Run in WSL2: kotlinc -script kotlin/dpi_proxy.main.kts -- --port $Port$ExtraArgs" -ForegroundColor Yellow
    }
}
