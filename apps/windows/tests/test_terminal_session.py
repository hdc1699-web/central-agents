"""Testes do terminal nativo do Windows."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from central_agents_windows.terminal_session import ConPtySession


@unittest.skipUnless(sys.platform == "win32", "ConPTY existe apenas no Windows")
class ConPtySessionTests(unittest.TestCase):
    """Confirma o fluxo de entrada e saída sem abrir a interface gráfica."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_powershell_receives_command_and_returns_output(self) -> None:
        marker = "CENTRAL_AGENTS_CONPTY_OK"
        output: list[str] = []
        session = ConPtySession(environment={"CENTRAL_AGENTS_TEST": marker})
        session.output.connect(output.append)

        try:
            session.start(str(Path.cwd()), columns=100, rows=30)
            self.assertTrue(session.running)
            session.resize(columns=120, rows=35)
            session.write("Write-Output $env:CENTRAL_AGENTS_TEST\r\n")

            deadline = time.monotonic() + 10
            while marker not in "".join(output) and time.monotonic() < deadline:
                self.application.processEvents()
                time.sleep(0.01)

            self.assertIn(marker, "".join(output))
        finally:
            session.stop()

        deadline = time.monotonic() + 5
        while session.running and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)
        self.assertFalse(session.running)


if __name__ == "__main__":
    unittest.main()
