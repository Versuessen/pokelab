@echo off
REM Launch PokeLab (installed in WSL). The window appears on your Windows desktop.
setlocal
set DISTRO=Ubuntu
set TARGET=~/pokelab
wsl.exe -d %DISTRO% -- bash -lc "cd %TARGET% && ./start-pokelab.sh"
if errorlevel 1 (
    echo.
    echo PokeLab could not start. Try:
    echo   wsl -d Ubuntu
    echo   cd ~/pokelab ^&^& source .venv/bin/activate ^&^& python pokelab.py --doctor
    pause
)
