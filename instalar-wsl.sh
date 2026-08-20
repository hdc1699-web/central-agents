#!/usr/bin/env bash
set -euo pipefail

if ! grep -qi microsoft /proc/version 2>/dev/null; then
  echo "Este instalador é destinado ao Ubuntu dentro do WSL 2."
  exit 1
fi

sudo apt-get update
sudo apt-get install -y \
  git python3 python3-gi python3-gi-cairo python3-cairo \
  gir1.2-gtk-3.0 gir1.2-vte-2.91 gir1.2-webkit2-4.1

mkdir -p "$HOME/.local/bin"
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ln -sf "$PROJECT_DIR/central_agents_ctl.py" \
  "$HOME/.local/bin/central-agentes"
ln -sf "$PROJECT_DIR/abrir-central.sh" "$HOME/.local/bin/central-agents-gui"

echo
echo "Dependências instaladas."
echo "Instale e autentique ao menos um CLI: Claude Code, Codex ou Gemini/Antigravity."
echo "Depois execute: ./abrir-central.sh"
