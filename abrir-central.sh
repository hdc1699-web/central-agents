#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$HOME"  # cwd herdado nunca pode ser repositorio (incidente 18/08/2026)
exec python3 "$SCRIPT_DIR/terminal_launcher.py"
