@echo off
chcp 65001 >nul
title AZRTUBE - Akis Linki Motoru
cd /d "%~dp0"

set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"

if defined PY goto :found

echo [1/2] Python bulunamadi, winget ile kuruluyor (birkaç dakika sürebilir)...
winget install --id Python.Python.3.13 -e --accept-package-agreements --accept-source-agreements --scope user --silent
echo.
echo Python kuruldu. Lutfen bu pencereyi kapatip BASLAT.bat dosyasini TEKRAR calistir.
pause
exit /b

:found
echo [2/2] Gerekli paketler kuruluyor: fastapi, uvicorn, yt-dlp
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo Paket kurulumu basarisiz. Internet baglantini kontrol edip tekrar dene.
  pause
  exit /b 1
)

echo.
echo AZRTUBE baslatiliyor... Tarayicida ac: http://localhost:8765
echo Kapatmak icin bu pencerede Ctrl+C.
echo.
start "" http://localhost:8765
%PY% server.py
pause
