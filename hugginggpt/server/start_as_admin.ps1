# Full system access for the assistant (ORION): starts it as administrator at every sign-in, without UAC prompts.
# Run once in PowerShell "as administrator" from hugginggpt\server:
#     powershell -ExecutionPolicy Bypass -File start_as_admin.ps1
# Remove it again:   powershell -ExecutionPolicy Bypass -File start_as_admin.ps1 -Remove
param(
    [string]$Config = "configs\config.pc.yaml",
    [string]$Python = "",
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$TaskName = "ORION (spravce)"
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Spust PowerShell jako spravce (pravy klik > Spustit jako spravce) a skript znovu." -ForegroundColor Yellow
    exit 1
}
if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Hotovo: asistent se uz nespousti jako spravce."
    exit 0
}
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Python) {
    $venv = Join-Path $here "..\..\.venv\Scripts\python.exe"
    $Python = if (Test-Path $venv) { (Resolve-Path $venv).Path } else { (Get-Command python).Source }
}
$action = New-ScheduledTaskAction -Execute $Python -Argument "awesome_chat.py --config `"$Config`" --mode server" -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# Interactive = on your desktop, so Jarvis can see the screen and use mouse and keyboard; Highest = administrator.
$who = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $who -Settings $settings -Force | Out-Null
# Restore points before system changes: turn on System Protection for C: if it is off.
try { Enable-ComputerRestore -Drive "$env:SystemDrive\" } catch { Write-Host "Ochranu systemu se nepodarilo zapnout: $_" }
Write-Host "Hotovo: asistent se po prihlaseni spusti jako spravce. Ted ho muzes spustit: Start-ScheduledTask -TaskName '$TaskName'"
