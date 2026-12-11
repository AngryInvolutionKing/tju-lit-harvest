@echo off
rem 双击打开「TJU 文献客户端」独立窗口（Edge --app，独立 profile，不占用日常浏览器窗口）
setlocal
set "PORT=8897"
set "PY=C:\Program Files\Python312\python.exe"
set "REPO=%~dp0.."
set "PROFILE=%LOCALAPPDATA%\TJU-Literature\client-edge"

powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue)) { Start-Process -FilePath '%PY%' -ArgumentList '-u','%REPO%\client\server.py','--port','%PORT%' -WindowStyle Hidden }"

start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --app="http://127.0.0.1:%PORT%/" --user-data-dir="%PROFILE%" --profile-directory="Default" --remote-debugging-port=9332 --start-maximized --no-first-run --no-default-browser-check
