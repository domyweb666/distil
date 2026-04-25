@echo off
setlocal
REM ASCII-only: works with default cmd.exe code page (no UTF-8 garble)
cd /d "%~dp0"

set "ROOT=%~dp0"
set "COMPOSE=%ROOT%docker\docker-compose.yml"

echo ==========================================
echo   AI NOTE - Docker + Backend + Frontend
echo ==========================================

echo.
echo [1/3] Docker: postgres + redis ...
where docker >nul 2>&1
if errorlevel 1 (
  echo [ERROR] docker not found. Start Docker Desktop first.
  pause
  exit /b 1
)

docker compose version >nul 2>&1
if errorlevel 1 (
  docker-compose -f "%COMPOSE%" up -d postgres redis
) else (
  docker compose -f "%COMPOSE%" up -d postgres redis
)
if errorlevel 1 (
  echo.
  echo [ERROR] Docker compose failed. Is Docker Desktop running?
  pause
  exit /b 1
)

echo.
echo [2/3] FastAPI backend (new window, port 8000) ...
if not exist "%ROOT%backend\.venv\Scripts\python.exe" (
  echo [ERROR] Missing backend\.venv\Scripts\python.exe
  echo In folder backend run: python -m venv .venv
  echo Then: .venv\Scripts\pip install -r requirements.txt
  pause
  exit /b 1
)
start "AI NOTE - Backend" cmd /k "cd /d ""%~dp0backend"" && .venv\Scripts\python.exe -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

echo.
echo [3/3] Next.js frontend (new window) ...
if not exist "%ROOT%frontend\node_modules\" (
  start "AI NOTE - Frontend" cmd /k "cd /d ""%~dp0frontend"" && npm install && npm run dev"
) else (
  start "AI NOTE - Frontend" cmd /k "cd /d ""%~dp0frontend"" && npm run dev"
)

echo.
echo Waiting 8 seconds ...
timeout /t 8 /nobreak >nul

start "" "http://localhost:3000"

echo.
echo Backend: http://127.0.0.1:8000 ^(IPv4 only^). Frontend default is same ^(127.0.0.1:8000^).
echo If connection fails: use 127.0.0.1 not localhost in frontend\.env.local NEXT_PUBLIC_API_URL , then restart npm run dev.
echo.
echo API docs: http://127.0.0.1:8000/docs
echo Stop DB: docker compose -f docker\docker-compose.yml stop
echo.
pause
