@echo off
REM Delegate to ASCII launcher so cmd.exe does not break on UTF-8
cd /d "%~dp0"
call "%~dp0start-ai-note.bat"
