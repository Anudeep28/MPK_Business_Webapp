@echo off
title MPK Property Desk
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
if errorlevel 1 (
  echo.
  echo The app stopped with an error. See the messages above.
  pause
)
