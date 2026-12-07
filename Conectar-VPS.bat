@echo off
title VPS Magaby Informatica
set HOST=root@187.77.59.185
set KEY=%USERPROFILE%\.ssh\id_ed25519

where ssh >nul 2>nul
if errorlevel 1 (
  echo No se encontro el cliente SSH de Windows.
  echo Instalalo en: Configuracion ^> Aplicaciones ^> Caracteristicas opcionales ^> Cliente OpenSSH
  pause
  exit /b 1
)

if not exist "%USERPROFILE%\.ssh" mkdir "%USERPROFILE%\.ssh"

if not exist "%KEY%" (
  echo Creando llave SSH...
  ssh-keygen -t ed25519 -f "%KEY%" -N ""
  echo.
)

ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -i "%KEY%" %HOST% exit >nul 2>nul
if errorlevel 1 (
  echo Instalando la llave en el VPS. Escribe la contrasena de root UNA sola vez:
  echo.
  type "%KEY%.pub" | ssh -o StrictHostKeyChecking=accept-new %HOST% "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
  echo.
)

echo Conectando a srv1805987 (187.77.59.185)...
echo.
ssh -i "%KEY%" %HOST%
echo.
echo Sesion terminada.
pause
