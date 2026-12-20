#!/bin/bash
# Reference solution: installs the simulator at /app/tran.py.
set -euo pipefail
APP_DIR="${APP_DIR:-/app}"
cp "$(dirname "$0")/tran.py" "$APP_DIR/tran.py"
