"""Caminhos utilizados pela edição nativa para Windows."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


def user_data_dir(
    environment: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Retorna a pasta privada em que o aplicativo guardará seus dados."""

    variables = os.environ if environment is None else environment
    local_app_data = variables.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Central de Agentes"

    user_home = Path.home() if home is None else home
    return user_home / "AppData" / "Local" / "Central de Agentes"
