"""Testes dos controles de sessões da janela principal."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QInputDialog, QWidget

from central_agents_windows.app import MainWindow
from central_agents_windows.agent_profiles import AgentSpec, ToolAvailability, TOOLS_BY_ID
from central_agents_windows.settings_store import AppSettings, SettingsStore
from central_agents_windows.workspace_manager import AgentWorkspace


class FakeTerminalView(QWidget):
    """Terminal leve para testar as abas sem iniciar outro PowerShell."""

    status_changed = Signal(str)
    instances: list["FakeTerminalView"] = []

    def __init__(self, working_directory: str, **options) -> None:
        super().__init__()
        self.working_directory = working_directory
        self.options = options
        self.closed = False
        self.instances.append(self)

    def close_terminal(self) -> None:
        self.closed = True


class FakeWorktreeManager:
    def __init__(self, workspace: AgentWorkspace) -> None:
        self.workspace = workspace

    def prepare(self, *_arguments) -> AgentWorkspace:
        return self.workspace


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        FakeTerminalView.instances.clear()

    def test_requests_onboarding_only_when_no_project_can_be_restored(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(Path(folder) / "configuracoes.json")
            window = MainWindow(store)
            try:
                self.assertTrue(window._needs_onboarding)
                self.assertFalse(window._selected_project)
            finally:
                window.close()

    def test_falls_back_to_an_available_recent_project(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / "projeto-recente"
            project.mkdir()
            store = SettingsStore(root / "configuracoes.json")
            store.save(
                AppSettings(
                    last_project=str(root / "projeto-removido"),
                    recent_projects=(str(project),),
                )
            )

            window = MainWindow(store)
            try:
                self.assertFalse(window._needs_onboarding)
                self.assertEqual(window._selected_project, str(project.resolve()))
            finally:
                window.close()

    def test_creates_and_activates_first_local_project(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = SettingsStore(root / "configuracoes.json")
            window = MainWindow(store)
            try:
                with patch(
                    "central_agents_windows.app.default_projects_directory",
                    return_value=root / "Projetos",
                ):
                    window.create_first_project(enable_history=False)

                project = root / "Projetos" / "Meu primeiro projeto"
                self.assertEqual(window._selected_project, str(project.resolve()))
                self.assertTrue((project / "README.md").is_file())
                self.assertFalse(window._needs_onboarding)
            finally:
                window.close()

    def test_restores_project_and_manages_independent_tabs(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "meu-projeto"
            project.mkdir()
            store = SettingsStore(Path(folder) / "dados" / "configuracoes.json")
            store.remember_project(project)

            with patch("central_agents_windows.app.TerminalView", FakeTerminalView):
                window = MainWindow(store)
                try:
                    self.assertEqual(window._selected_project, str(project.resolve()))
                    window.start_terminal()
                    window.start_terminal()
                    self.assertEqual(window.terminal_tabs.count(), 2)
                    self.assertEqual(
                        [item.working_directory for item in FakeTerminalView.instances],
                        [str(project.resolve()), str(project.resolve())],
                    )

                    with patch.object(
                        QInputDialog,
                        "getText",
                        return_value=("Revisão do projeto", True),
                    ):
                        window.rename_terminal(0)
                    self.assertEqual(
                        window.terminal_tabs.tabText(0),
                        "◆ Revisão do projeto · PowerShell",
                    )

                    first = FakeTerminalView.instances[0]
                    window.close_terminal(0)
                    self.assertTrue(first.closed)
                    self.assertEqual(window.terminal_tabs.count(), 1)

                    window.close_all_terminals()
                    self.assertTrue(FakeTerminalView.instances[1].closed)
                    self.assertEqual(window.terminal_tabs.count(), 0)
                    self.assertEqual(window.open_terminal.text(), "Novo agente")
                finally:
                    window.close()

    def test_starts_identified_orchestrator_with_selected_tool(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "produto"
            project.mkdir()
            store = SettingsStore(Path(folder) / "configuracoes.json")
            codex = ToolAvailability(
                TOOLS_BY_ID["codex"],
                r"C:\ferramentas\codex.exe",
            )
            spec = AgentSpec(
                name="Coordenador",
                role="Orquestrador",
                tool_id="codex",
                mission="Organizar a entrega.",
                orchestrator=True,
            )

            with patch("central_agents_windows.app.TerminalView", FakeTerminalView):
                window = MainWindow(store)
                try:
                    window.activate_project(str(project))
                    self.assertTrue(window.start_agent(spec, {"codex": codex}))
                    terminal = FakeTerminalView.instances[0]
                    self.assertEqual(terminal.options["process_label"], "OpenAI Codex")
                    self.assertEqual(
                        terminal.options["environment"]["CENTRAL_AGENT_ROLE"],
                        "Orquestrador",
                    )
                    self.assertIn("★ Coordenador", window.terminal_tabs.tabText(0))
                    self.assertIn("Principal", window.active_agent_title.text())
                finally:
                    window.close()

    def test_prepares_isolated_workspace_without_blocking_interface(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / "produto"
            workspace_path = root / "worktree-agente"
            project.mkdir()
            workspace_path.mkdir()
            workspace = AgentWorkspace(
                working_directory=workspace_path,
                original_project=project,
                isolated=True,
                branch="central/windows/qa-123",
            )
            store = SettingsStore(root / "configuracoes.json")
            powershell = ToolAvailability(
                TOOLS_BY_ID["powershell"],
                r"C:\Windows\powershell.exe",
            )
            spec = AgentSpec(
                name="QA",
                role="Revisor QA / Segurança",
                tool_id="powershell",
                use_worktree=True,
            )

            with patch("central_agents_windows.app.TerminalView", FakeTerminalView):
                window = MainWindow(store)
                try:
                    window.activate_project(str(project))
                    window._workspace_manager = FakeWorktreeManager(workspace)
                    self.assertTrue(
                        window.start_agent(spec, {"powershell": powershell})
                    )
                    deadline = time.monotonic() + 5
                    while window.terminal_tabs.count() == 0 and time.monotonic() < deadline:
                        self.application.processEvents()
                        time.sleep(0.01)

                    self.assertEqual(window.terminal_tabs.count(), 1)
                    terminal = FakeTerminalView.instances[0]
                    self.assertEqual(terminal.working_directory, str(workspace_path))
                    self.assertEqual(
                        terminal.options["environment"]["CENTRAL_AGENT_BRANCH"],
                        workspace.branch,
                    )
                    self.assertIn(workspace.branch, window.active_agent_title.text())
                finally:
                    window.close()


if __name__ == "__main__":
    unittest.main()
