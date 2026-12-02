#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ -f .venv/bin/python ]; then
    exec .venv/bin/python pokelab.py "$@"
else
    echo "Virtual environment not found. Run: bash setup/setup.sh"
    exit 1
fi
