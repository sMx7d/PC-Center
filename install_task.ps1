<#
 Registers "PC Headquarters" in Task Scheduler:
   - starts at your logon (Run only when user is logged on)
   - highest privileges (needed for Safe Mode and controlling admin windows)
   - restarts automatically if it crashes (every minute, up to 5 times)
 Run in an ADMIN PowerShell:   .\install_task.ps1
 Remove it with:               Unregister-ScheduledTask -TaskName "PC Headquarters" -Confirm:$false
#>
param([string]$PythonW = "", [string]$TaskName = "PC Headquarters", [switch]$NoStart)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $PythonW) {
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmd) { $PythonW = $cmd.Source }
    else {
        try { $PythonW = (& py -3 -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))").Trim() } catch {}
    }
}
if (-not $PythonW -or -not (Test-Path $PythonW)) { throw "pythonw.exe not found. Run: .\install_task.ps1 -PythonW 'C:\Path\To\pythonw.exe'" }
if (-not (Test-Path (Join-Path $here ".env"))) { throw "Create .env first (copy .env.example to .env and fill it in)." }

$script    = Join-Path $here "shutdownBot.pyw"
$user      = "$env:USERDOMAIN\$env:USERNAME"
$action    = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$script`"" -WorkingDirectory $here
$trigger   = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = "PT15S"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
             -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
if ($NoStart) {
    Write-Host "Done. '$TaskName' is registered (not started yet - fill in .env first). Python: $PythonW"
} else {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Done. '$TaskName' is registered and started. Python: $PythonW"
}
