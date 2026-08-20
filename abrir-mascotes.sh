#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$HOME"
exec python3 "$SCRIPT_DIR/mascotes_flutuantes.py"
