@echo off
REM PokeLab browser interface - works even when WSLg cannot render windows.
setlocal
set DISTRO=Ubuntu
set TARGET=~/pokelab
echo Starting PokeLab in browser mode...
start "" http://localhost:8770
wsl.exe -d %DISTRO% -- bash -lc "cd %TARGET% && ./start-pokelab.sh --web"
pause
