@echo off
setlocal
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3.12 -m venv .venv 2>nul
    if not exist "%PY%" py -3 -m venv .venv 2>nul
  ) else (
    where python >nul 2>nul
    if not errorlevel 1 python -m venv .venv
  )
)

if not exist "%PY%" (
  echo Python 3.12+ nao encontrado. Instale o Python e tente novamente.
  pause
  exit /b 1
)

"%PY%" -c "import aiohttp, argon2, PIL" >nul 2>nul
if errorlevel 1 (
  echo Instalando dependencias...
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Falha ao instalar as dependencias.
    pause
    exit /b 1
  )
  "%PY%" -m pip check
)

echo Iniciando Gartic Revival... (Ctrl+C para parar)
"%PY%" -m revival %*
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" pause
exit /b %CODE%
