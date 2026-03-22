@echo off
chcp 65001 >nul
echo ============================================
echo   AI NOTE Autoresearch - 自動優化實驗
echo ============================================
echo.

cd /d "E:\AI NOTE"

REM 自動提交所有未提交的變更（包含 submodule）
git add -A >nul 2>&1
git diff --cached --quiet 2>nul
if errorlevel 1 (
    echo [!] 有未提交的變更，先自動提交...
    git commit -m "pre-autoresearch snapshot"
    echo.
)

REM 檢查 untracked files 也要提交
for /f %%i in ('git status --porcelain 2^>nul') do (
    echo [!] 有未追蹤的檔案，自動提交...
    git add -A
    git commit -m "pre-autoresearch snapshot"
    goto :clean_done
)
:clean_done

REM 預設跑 30 輪（整晚），最低改善 0.5 分才保留
set MAX_ITER=30
set MIN_IMPROVE=0.5

REM 支援命令列參數覆蓋
if not "%1"=="" set MAX_ITER=%1
if not "%2"=="" set MIN_IMPROVE=%2

echo 設定：最多 %MAX_ITER% 輪實驗，改善門檻 %MIN_IMPROVE% 分
echo 預估費用：每輪約 $0.05-0.15（取決於 prompt 長度）
echo 預估時間：每輪約 2-3 分鐘
echo.
echo 按任意鍵開始，或 Ctrl+C 取消...
pause >nul

echo.
echo 開始執行...
echo.

backend\.venv\Scripts\python.exe autoresearch/run.py --max-iterations %MAX_ITER% --min-improvement %MIN_IMPROVE%

echo.
echo ============================================
echo   實驗完成！結果存放在 autoresearch/results/
echo   實驗紀錄：autoresearch/experiment_log.jsonl
echo ============================================
echo.
echo 按任意鍵關閉視窗...
pause >nul
