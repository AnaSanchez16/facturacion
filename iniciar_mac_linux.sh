#!/bin/sh
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  echo "Instalando por primera vez..."
  python3 -m venv venv
fi
./venv/bin/python -m pip install -q -r requirements.txt
./venv/bin/python app.py
