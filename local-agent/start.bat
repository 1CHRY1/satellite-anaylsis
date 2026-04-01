@echo off
cd /d "%~dp0"
title satellite-local-agent
echo Starting satellite local agent...
.\python-env\python.exe agent\main.py
pause
