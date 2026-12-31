@echo off
chcp 65001 >nul
setlocal
title ArcReel Dev Launcher
set "ROOT=%~dp0"

echo [ArcReel] 清理残留端口占用 (1241 / 5173)...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":1241" ^| findstr "LISTENING"') do taskkill /F /PID %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":5173" ^| findstr "LISTENING"') do taskkill /F /PID %%a >nul 2>&1

if not exist "%ROOT%.venv\" (
    echo [ArcReel] 首次运行：安装后端依赖（uv sync）...
    pushd "%ROOT%"
    call uv sync
    popd
)
if not exist "%ROOT%frontend\node_modules\" (
    echo [ArcReel] 首次运行：安装前端依赖（pnpm install）...
    pushd "%ROOT%frontend"
    call pnpm install
    popd
)

echo [ArcReel] 启动后端 http://127.0.0.1:1241 ...
cd /d "%ROOT%"
start "ArcReel Backend (1241)" cmd /k uv run uvicorn server.app:app --port 1241

echo [ArcReel] 启动前端 http://localhost:5173 ...
cd /d "%ROOT%frontend"
start "ArcReel Frontend (5173)" cmd /k pnpm dev

cd /d "%ROOT%"
echo.
echo [ArcReel] 两个服务已在各自窗口启动，关闭窗口即停止对应服务。
echo [ArcReel] 按任意键关闭本启动窗口...
pause >nul
endlocal
