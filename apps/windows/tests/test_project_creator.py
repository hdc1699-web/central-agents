"""Testes da criação segura de projetos locais."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from central_agents_windows.project_creator import (
    ProjectCreationError,
    ProjectCreator,
    safe_project_name,
)


class ProjectCreatorTests(unittest.TestCase):
    def test_creates_project_and_initial_readme(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            result = ProjectCreator().create(Path(folder) / "Projetos", "Minha ideia")

            self.assertEqual(result.path.name, "Minha ideia")
            self.assertTrue(result.path.is_dir())
            self.assertTrue(result.readme_created)
            self.assertIn(
                "Nada é enviado",
                (result.path / "README.md").read_text(encoding="utf-8"),
            )

    def test_uses_a_new_name_without_overwriting_existing_folder(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            existing = base / "Meu projeto"
            existing.mkdir()
            protected = existing / "dados.txt"
            protected.write_text("preservar", encoding="utf-8")

            result = ProjectCreator().create(base, "Meu projeto")

            self.assertEqual(result.path.name, "Meu projeto 2")
            self.assertEqual(protected.read_text(encoding="utf-8"), "preservar")

    def test_sanitizes_invalid_and_reserved_windows_names(self) -> None:
        self.assertEqual(safe_project_name('  Estudo: IA?  '), "Estudo IA")
        self.assertEqual(safe_project_name("CON"), "CON projeto")
        self.assertEqual(safe_project_name("ação prática"), "ação prática")

    def test_rejects_name_without_valid_characters(self) -> None:
        with self.assertRaises(ProjectCreationError):
            safe_project_name("...   ")


if __name__ == "__main__":
    unittest.main()
