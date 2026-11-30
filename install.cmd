@echo off
cd /d "%~dp0"
where uv >nul 2>&1
if errorlevel 1 (
  echo Install uv from https://docs.astral.sh/uv/getting-started/installation/ and reopen this installer.
  pause
  exit /b 1
)
uv run --locked setup_local.py
pause
