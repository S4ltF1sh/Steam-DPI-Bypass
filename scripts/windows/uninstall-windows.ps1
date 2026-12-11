$ErrorActionPreference = "SilentlyContinue"

# 1. Remove AutoConfigURL from Windows Internet Settings
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings"
Remove-ItemProperty -Path $RegPath -Name "AutoConfigURL"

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

Write-Host "[OK] Disabled Windows System Proxy PAC." -ForegroundColor Green

# 2. Remove scheduled task & stop running proxy (Python or Kotlin)
$TaskName = "SteamDPIBypassProxy"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "[OK] Removed startup task ($TaskName)." -ForegroundColor Green
}

Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -like "*dpi_proxy.py*" -or $_.CommandLine -like "*dpi_proxy.main.kts*"
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
    Write-Host "[OK] Stopped proxy process (PID $($_.ProcessId))." -ForegroundColor Green
}
