@echo off
setlocal
echo Solo en el mini PC que NO emite. El perfil de prueba no tiene codificadores.
powershell.exe -NoLogo -NoProfile -File "%~dp0Preparar prueba.ps1" -Caso 010
if errorlevel 1 pause
endlocal
