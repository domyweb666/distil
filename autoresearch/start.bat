@echo off
chcp 65001 >nul 2>nul

cd /d "E:\AI NOTE"

echo ============================================
echo   AI NOTE Autoresearch
echo ============================================
echo.

REM Auto-commit any uncommitted changes
git add -A >nul 2>nul
git diff --cached --quiet 2>nul
if errorlevel 1 (
    echo [!] Auto-committing changes...
    git commit -m "pre-autoresearch snapshot" >nul 2>nul
    echo     Done.
    echo.
)

REM Check for untracked files
for /f %%i in ('git status --porcelain 2^>nul') do (
    git add -A >nul 2>nul
    git commit -m "pre-autoresearch snapshot" >nul 2>nul
    goto :clean_done
)
:clean_done

set MAX_ITER=30
set MIN_IMPROVE=0.5

if not "%1"=="" set MAX_ITER=%1
if not "%2"=="" set MIN_IMPROVE=%2

echo   Max iterations: %MAX_ITER%
echo   Min improvement: %MIN_IMPROVE%
echo   Est. cost: ~$0.05-0.15 per iteration
echo   Est. time: ~2-3 min per iteration
echo.
echo   Press any key to start, Ctrl+C to cancel...
pause >nul

echo.
echo   Starting...
echo.

backend\.venv\Scripts\python.exe autoresearch/run.py --max-iterations %MAX_ITER% --min-improvement %MIN_IMPROVE%

echo.
echo ============================================
echo   Done! Results: autoresearch/results/
echo   Log: autoresearch/experiment_log.jsonl
echo ============================================
echo.
echo   Press any key to close...
pause >nul
