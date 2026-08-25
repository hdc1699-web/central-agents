"""Testes das configurações locais da edição Windows."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from central_agents_windows.settings_store import AppSettings, SettingsStore


class SettingsStoreTests(unittest.TestCase):
    def test_missing_or_invalid_file_uses_safe_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "configuracoes.json"
            store = SettingsStore(path)
            self.assertEqual(store.load(), AppSettings())
            path.write_text("{arquivo inválido", encoding="utf-8")
            self.assertEqual(store.load(), AppSettings())

    def test_remembers_latest_projects_without_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "Projeto Árvore"
            second = root / "Outro projeto"
            first.mkdir()
            second.mkdir()
            store = SettingsStore(root / "dados" / "configuracoes.json")

            store.remember_project(first)
            settings = store.remember_project(second)
            settings = store.remember_project(first)

            self.assertEqual(settings.last_project, str(first.resolve()))
            self.assertEqual(
                settings.recent_projects,
                (str(first.resolve()), str(second.resolve())),
            )
            self.assertEqual(store.load(), settings)


if __name__ == "__main__":
    unittest.main()
