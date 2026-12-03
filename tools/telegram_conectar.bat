@echo off
chcp 65001 >nul
cd /d "%~dp0.."
python -X utf8 tools\telegram_conectar.py
echo.
pause
