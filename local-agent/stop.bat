@echo off
taskkill /f /fi "WINDOWTITLE eq satellite-local-agent" 2>nul
echo Agent stopped.
pause
