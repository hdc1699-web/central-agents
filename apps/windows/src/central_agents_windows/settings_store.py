"""Persistência pequena e legível das preferências da edição Windows."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .paths import user_data_dir


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Preferências que podem ser restauradas ao abrir o aplicativo."""

    last_project: str = ""
    recent_projects: tuple[str, ...] = ()


class SettingsStore:
    """Lê e grava configurações em JSON UTF-8, sem usar o Registro do Windows."""

    max_recent_projects = 8

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or user_data_dir() / "configuracoes.json"

    def load(self) -> AppSettings:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
            return AppSettings()

        if not isinstance(data, dict):
            return AppSettings()

        last_project = data.get("ultimo_projeto", "")
        recent_projects = data.get("projetos_recentes", [])
        if not isinstance(last_project, str):
            last_project = ""
        if not isinstance(recent_projects, list):
            recent_projects = []

        normalized: list[str] = []
        seen: set[str] = set()
        for item in recent_projects:
            if not isinstance(item, str) or not item.strip():
                continue
            key = os.path.normcase(item)
            if key in seen:
                continue
            seen.add(key)
            normalized.append(item)

        return AppSettings(
            last_project=last_project,
            recent_projects=tuple(normalized[: self.max_recent_projects]),
        )

    def remember_project(self, project: str | Path) -> AppSettings:
        project_path = str(Path(project).expanduser().resolve())
        current = self.load()
        project_key = os.path.normcase(project_path)
        recent = [
            item
            for item in current.recent_projects
            if os.path.normcase(item) != project_key
        ]
        recent.insert(0, project_path)
        updated = AppSettings(
            last_project=project_path,
            recent_projects=tuple(recent[: self.max_recent_projects]),
        )
        self.save(updated)
        return updated

    def save(self, settings: AppSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(f"{self.path.suffix}.tmp")
        content = json.dumps(
            {
                "versao": 1,
                "ultimo_projeto": settings.last_project,
                "projetos_recentes": list(settings.recent_projects),
            },
            ensure_ascii=False,
            indent=2,
        )
        temporary.write_text(f"{content}\n", encoding="utf-8")
        temporary.replace(self.path)
