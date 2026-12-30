#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
if [ ! -f .venv/dependencias_v2.ok ]; then
  .venv/bin/python -m pip install -r requirements.txt
  touch .venv/dependencias_v2.ok
fi
exec .venv/bin/python executar.py
