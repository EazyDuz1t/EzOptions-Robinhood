#!/usr/bin/env bash
# One-command setup + run for macOS / Linux / WSL.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv 2>/dev/null || { rm -rf .venv; python3 -m virtualenv .venv || virtualenv .venv; }
fi
. .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
python ezoptions_robinhood.py
