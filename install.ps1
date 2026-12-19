<#
 PC Headquarters installer. Run in PowerShell (not as admin for the setup itself):
     .\install.ps1
 It creates a virtual environment, installs the packages, creates .env if missing,
 and offers to start the bot at logon (admin rights are only needed for that step).
#>
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
Write-Host "`nPC Headquarters installer" -ForegroundColor Cyan

# 1) Python
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { throw "Python 3 is not installed. Get it from https://www.python.org/downloads/ (tick 'Add to PATH')." }

# 2) virtual environment
if (-not (Test-Path ".venv")) { Write-Host "Creating virtual environment..."; & py -3 -m venv .venv }
$venvPy  = Join-Path $here ".venv\Scripts\python.exe"
$venvPyw = Join-Path $here ".venv\Scripts\pythonw.exe"

# 3) packages
Write-Host "Installing packages (this takes a minute)..."
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r requirements.txt --quiet

# 4) .env
$envCreated = $false
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $envCreated = $true
    Write-Host "Created .env - open it and paste your TELEGRAM_TOKEN (from @BotFather)." -ForegroundColor Yellow
}

# 5) autostart (optional)
$answer = Read-Host "Start PC Headquarters automatically when you log in? (y/N)"
if ($answer -match '^(y|yes)$') {
    $task = Join-Path $here "install_task.ps1"
    $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$task`"", "-PythonW", "`"$venvPyw`"")
    if ($envCreated) { $argList += "-NoStart" }
    $psExe = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { "pwsh.exe" } else { "powershell.exe" }
    Start-Process -FilePath $psExe -Verb RunAs -Wait -ArgumentList $argList
} else {
    Write-Host "OK - start it any time with run_debug.bat"
}
Write-Host "`nDone. Next: open .env, paste the token, then run run_debug.bat and send /start to your bot.`n" -ForegroundColor Green
