# Starts ORION as administrator at every sign-in, without UAC prompts, so PC control has full
# system access (services, drivers, registry; see PC_NAVOD.md) and the performance monitor can act.
# A Task Scheduler task "ORION (spravce)" with the highest privileges runs start-orion.ps1 on your
# desktop (Interactive, so ORION can see the screen and use mouse and keyboard). It is the same task
# hugginggpt\server\start_as_admin.ps1 makes, so either script replaces the other's task.
#   admin-autostart-orion.ps1            set it up (asks for administrator once, UAC)
#   admin-autostart-orion.ps1 -Remove    remove it again (ORION then starts normally)
# The installer runs it when "start as administrator" is on (default); ORION Hub can switch it.
param([switch]$Remove, [string]$TaskName = "ORION (spravce)")
$ErrorActionPreference = "Stop"
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    # ask for administrator once and run this script again elevated
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-TaskName", "`"$TaskName`"")
    if ($Remove) { $arguments += "-Remove" }
    try {
        $p = Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
        exit $p.ExitCode
    } catch {
        Write-Host "Prava spravce nebyla povolena / administrator rights were not granted."
        exit 2
    }
}
if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    exit 0
}
$start = Join-Path $PSScriptRoot "start-orion.ps1"
$ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$action = New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$start`"" -WorkingDirectory $root
$user = "$env:USERDOMAIN\$env:USERNAME"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$who = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
# start-orion.ps1 starts the servers and ends, so no time limit is needed for it; the servers keep running
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $who -Settings $settings -Force | Out-Null
# restore points before system changes: turn on System Protection for the system drive if it is off
try { Enable-ComputerRestore -Drive "$env:SystemDrive\" } catch { }
exit 0
