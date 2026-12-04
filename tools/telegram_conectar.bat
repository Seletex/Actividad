@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo.
echo ============================================
echo  Conexion de Telegram - Mesa de Ayuda
echo ============================================
echo.
echo  1. Abre Telegram y busca @BotFather
echo  2. Envia /mybots y elige RawDataBot 2.0
echo  3. Toca "API Token" y luego "Copiar"
echo.
echo Vuelve aqui y presiona una tecla.
echo (El token se leera del portapapeles, no se vera en pantalla)
echo.
pause >nul
python -X utf8 tools\telegram_conectar.py --portapapeles
echo.
pause
