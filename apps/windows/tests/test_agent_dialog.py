"""Testes do filtro de modelos no diálogo de agentes."""

from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from central_agents_windows.agent_dialog import AgentDialog
from central_agents_windows.agent_profiles import TOOLS_BY_ID, ToolAvailability
from central_agents_windows.workspace_manager import RepositoryInfo


class AgentDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.availability = {
            tool_id: ToolAvailability(tool, rf"C:\ferramentas\{tool_id}.exe")
            for tool_id, tool in TOOLS_BY_ID.items()
        }
        self.dialog = AgentDialog(
            self.availability,
            allow_orchestrator=True,
            repository=RepositoryInfo(True, True, has_commits=True),
        )

    def tearDown(self) -> None:
        self.dialog.close()

    def _select_tool(self, tool_id: str) -> None:
        self.dialog.tool.setCurrentIndex(self.dialog.tool.findData(tool_id))

    def _model_ids(self) -> list[str]:
        return [
            str(self.dialog.model.itemData(index) or "")
            for index in range(self.dialog.model.count())
        ]

    def test_filters_models_when_tool_changes(self) -> None:
        self._select_tool("codex")
        self.assertIn("gpt-5.6-sol", self._model_ids())
        self.assertNotIn("gemini-2.5-pro", self._model_ids())

        self._select_tool("gemini")
        self.assertIn("gemini-2.5-pro", self._model_ids())
        self.assertNotIn("gpt-5.6-sol", self._model_ids())

    def test_selected_model_is_saved_in_agent_spec(self) -> None:
        self._select_tool("claude")
        self.dialog.model.setCurrentIndex(self.dialog.model.findData("opus"))

        self.assertEqual(self.dialog.agent_spec().model, "opus")
        self.assertIn("depende da sua conta", self.dialog.model_status.text())

    def test_powershell_disables_model_filter(self) -> None:
        self._select_tool("powershell")

        self.assertFalse(self.dialog.model.isEnabled())
        self.assertEqual(self.dialog.agent_spec().model, "")
        self.assertIn("não usa IA", self.dialog.model_status.text())


if __name__ == "__main__":
    unittest.main()
