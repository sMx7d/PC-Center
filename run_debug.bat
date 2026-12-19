@echo off
rem Runs the bot in a console window so you can watch the log live (close it to stop).
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" shutdownBot.pyw
) else (
    python shutdownBot.pyw
)
pause
