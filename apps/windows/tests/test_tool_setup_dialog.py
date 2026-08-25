"""Testes do diagnóstico visual das ferramentas externas."""

from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from central_agents_windows.agent_profiles import TOOLS_BY_ID, ToolAvailability
from central_agents_windows.tool_setup_dialog import ToolSetupDialog


def availability(**executables: str | None) -> dict[str, ToolAvailability]:
    return {
        tool_id: ToolAvailability(tool, executables.get(tool_id))
        for tool_id, tool in TOOLS_BY_ID.items()
    }


class ToolSetupDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_distinguishes_ai_cli_from_local_powershell(self) -> None:
        dialog = ToolSetupDialog(
            availability(
                codex=r"C:\ferramentas\codex.exe",
                powershell=r"C:\Windows\powershell.exe",
            )
        )
        try:
            self.assertEqual(dialog._status_labels["codex"].text(), "CLI detectada")
            self.assertEqual(dialog._status_labels["powershell"].text(), "Disponível")
            self.assertEqual(dialog._status_labels["claude"].text(), "Não detectada")
            self.assertIn("1 ferramenta(s) de IA", dialog.summary.text())
        finally:
            dialog.close()

    def test_refreshes_detection_without_installing_any_tool(self) -> None:
        refreshed = availability(
            claude=r"C:\ferramentas\claude.cmd",
            powershell=r"C:\Windows\powershell.exe",
        )
        dialog = ToolSetupDialog(availability(), detector=lambda: refreshed)
        try:
            dialog.refresh()
            self.assertEqual(dialog._status_labels["claude"].text(), "CLI detectada")
            self.assertIn("claude.cmd", dialog._path_labels["claude"].text())
        finally:
            dialog.close()


if __name__ == "__main__":
    unittest.main()
