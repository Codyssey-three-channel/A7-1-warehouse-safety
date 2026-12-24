@echo off
rem Runs qwen.ps1 without changing the execution policy. Example: scripts\training\qwen\windows\qwen.cmd check
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0qwen.ps1" %*
