"""Testes do isolamento Git por agente."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from central_agents_windows.workspace_manager import WorktreeError, WorktreeManager


@unittest.skipUnless(shutil.which("git"), "Git não está instalado")
class WorktreeManagerTests(unittest.TestCase):
    def git(self, repository: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [shutil.which("git"), "-C", str(repository), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )

    def test_creates_unique_branch_from_last_commit(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repository = root / "Projeto com espaços"
            repository.mkdir()
            self.git(repository, "init")
            self.git(repository, "config", "user.name", "Teste Central")
            self.git(repository, "config", "user.email", "teste@local.invalid")
            source = repository / "estado.txt"
            source.write_text("versão commitada\n", encoding="utf-8")
            self.git(repository, "add", "estado.txt")
            self.git(repository, "commit", "-m", "estado inicial")
            source.write_text("mudança ainda local\n", encoding="utf-8")

            manager = WorktreeManager(root / "worktrees", shutil.which("git"))
            info = manager.inspect(repository)
            self.assertTrue(info.is_repository)
            self.assertTrue(info.has_local_changes)

            workspace = manager.prepare(
                repository,
                "abc123def4",
                "Revisor QA / Segurança",
            )
            try:
                self.assertTrue(workspace.isolated)
                self.assertTrue(workspace.working_directory.is_dir())
                self.assertEqual(
                    (workspace.working_directory / "estado.txt").read_text(
                        encoding="utf-8"
                    ),
                    "versão commitada\n",
                )
                branch = self.git(
                    workspace.working_directory,
                    "branch",
                    "--show-current",
                ).stdout.strip()
                self.assertEqual(branch, workspace.branch)
                self.assertTrue(branch.startswith("central/windows/revisor-qa-seguranca-"))
            finally:
                self.git(repository, "worktree", "remove", "--force", str(workspace.working_directory))
                self.git(repository, "branch", "-D", workspace.branch)

    def test_initializes_local_history_without_remote(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / "Pasta local"
            project.mkdir()
            (project / ".gitignore").write_text("segredo.env\n", encoding="utf-8")
            (project / "documento.txt").write_text("conteúdo local\n", encoding="utf-8")
            (project / "segredo.env").write_text("TOKEN=local\n", encoding="utf-8")
            manager = WorktreeManager(root / "worktrees", shutil.which("git"))

            result = manager.initialize(project)

            self.assertTrue(result.created_repository)
            self.assertTrue(result.repository.has_commits)
            self.assertEqual(result.files_added, 2)
            tracked = self.git(project, "ls-files").stdout.splitlines()
            self.assertEqual(sorted(tracked), [".gitignore", "documento.txt"])
            self.assertEqual(self.git(project, "remote").stdout.strip(), "")
            self.assertEqual(
                self.git(project, "log", "-1", "--pretty=%s").stdout.strip(),
                "chore: criar ponto inicial local",
            )

            workspace = manager.prepare(project, "local123", "Agente Local")
            try:
                self.assertTrue((workspace.working_directory / "documento.txt").is_file())
                self.assertFalse((workspace.working_directory / "segredo.env").exists())
            finally:
                self.git(project, "worktree", "remove", "--force", str(workspace.working_directory))
                self.git(project, "branch", "-D", workspace.branch)

    def test_rejects_folder_outside_git_repository(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manager = WorktreeManager(root / "worktrees", shutil.which("git"))
            with self.assertRaises(WorktreeError):
                manager.prepare(root, "sessao123", "Agente")


if __name__ == "__main__":
    unittest.main()
