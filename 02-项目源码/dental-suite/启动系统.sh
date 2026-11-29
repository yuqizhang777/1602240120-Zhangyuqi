#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [ ! -x .venv/bin/python ]; then
  python3 -c 'import sys; assert sys.version_info >= (3,12), "Python 3.12+ required"'
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.lock.txt
fi
exec .venv/bin/python run.py
