#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
  if command -v python3.12 >/dev/null 2>&1; then
    BASE_PY=python3.12
  elif command -v python3 >/dev/null 2>&1; then
    BASE_PY=python3
  else
    echo "Python 3.12+ nao encontrado. Instale o Python e tente novamente." >&2
    exit 1
  fi
  "$BASE_PY" -m venv .venv
fi

if ! "$PY" -c "import aiohttp, argon2, PIL" >/dev/null 2>&1; then
  echo "Instalando dependencias..."
  "$PY" -m pip install -r requirements.txt
  "$PY" -m pip check
fi

echo "Iniciando Gartic Revival... (Ctrl+C para parar)"
exec "$PY" -m revival "$@"
