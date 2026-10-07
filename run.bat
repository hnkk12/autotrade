@echo off
cd /d "%~dp0"
title autotrade bot
".venv\Scripts\python.exe" -m bot.main
pause
