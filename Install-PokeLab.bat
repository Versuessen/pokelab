@echo off
REM PokeLab installer - double-click this.
setlocal
cd /d "%~dp0"

where powershell >nul 2>&1
if errorlevel 1 (
    echo PowerShell was not found. This is unusual on Windows 10/11.
    echo Open PowerShell manually and run:
    echo     .\installer\PokeLab-Installer.ps1
    pause
    exit /b 1
)

if not exist "installer\PokeLab-Installer.ps1" (
    echo Could not find installer\PokeLab-Installer.ps1
    echo.
    echo Extract the ENTIRE zip to a real folder first, then run this file
    echo from inside the extracted folder. Running it from inside the zip
    echo viewer will not work.
    pause
    exit /b 1
)

start "" powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "installer\PokeLab-Installer.ps1"
exit /b 0
