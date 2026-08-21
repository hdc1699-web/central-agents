"""Caminhos de configuração compartilhados entre os sistemas operacionais."""

from __future__ import annotations

import os
from pathlib import Path


def user_config_dir(home=None, environ=None, platform_name=None):
    """Retorna a pasta gravável de configuração do usuário atual."""
    home = Path.home() if home is None else Path(home)
    environ = os.environ if environ is None else environ
    platform_name = os.name if platform_name is None else platform_name

    if platform_name == "nt":
        base = Path(environ.get("APPDATA") or home / "AppData" / "Roaming")
        return base / "Central de Agentes"

    base = Path(environ.get("XDG_CONFIG_HOME") or home / ".config")
    return base / "central-agentes"


def existing_config_file(current, legacy):
    """Prefere o caminho atual, recorrendo ao arquivo legado apenas na migração."""
    current = Path(current)
    legacy = Path(legacy)
    return current if current.exists() or not legacy.exists() else legacy
