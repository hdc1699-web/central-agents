"""Teste de integração entre a página do terminal e o Qt."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from central_agents_windows.terminal_widget import TerminalView


@unittest.skipUnless(sys.platform == "win32", "O terminal é exclusivo do Windows")
class TerminalViewTests(unittest.TestCase):
    """Confirma que o xterm.js inicia e se conecta ao PowerShell."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def wait_until(self, predicate, timeout: float = 10) -> bool:
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)
        return bool(predicate())

    def test_terminal_page_loads_and_starts_powershell(self) -> None:
        loaded: list[bool] = []
        status: list[str] = []
        has_xterm: list[bool] = []
        view = TerminalView(str(Path.cwd()))
        view.loadFinished.connect(loaded.append)
        view.status_changed.connect(status.append)
        view.resize(900, 400)
        view.show()

        try:
            self.assertTrue(self.wait_until(lambda: bool(loaded)))
            self.assertTrue(loaded[-1])
            view.page().runJavaScript(
                "Boolean(document.querySelector('.xterm'))",
                has_xterm.append,
            )
            self.assertTrue(self.wait_until(lambda: bool(has_xterm)))
            self.assertTrue(has_xterm[-1])
            self.assertTrue(
                self.wait_until(
                    lambda: any("PowerShell ativo" in item for item in status)
                )
            )
        finally:
            view.close_terminal()
            view.close()
            view.deleteLater()
            self.application.processEvents()

    def test_two_terminals_keep_their_outputs_separate(self) -> None:
        markers = ("TERMINAL_UM_OK", "TERMINAL_DOIS_OK")
        outputs: tuple[list[str], list[str]] = ([], [])
        statuses: tuple[list[str], list[str]] = ([], [])
        views = (TerminalView(str(Path.cwd())), TerminalView(str(Path.cwd())))

        for index, view in enumerate(views):
            view._bridge.output.connect(outputs[index].append)
            view.status_changed.connect(statuses[index].append)
            view.resize(700, 320)
            view.show()

        try:
            self.assertTrue(
                self.wait_until(
                    lambda: all(
                        any("PowerShell ativo" in item for item in status)
                        for status in statuses
                    )
                )
            )
            for index, view in enumerate(views):
                view._bridge.write(f"Write-Output '{markers[index]}'\r\n")

            self.assertTrue(
                self.wait_until(
                    lambda: all(
                        marker in "".join(outputs[index])
                        for index, marker in enumerate(markers)
                    )
                )
            )
            self.assertNotIn(markers[0], "".join(outputs[1]))
            self.assertNotIn(markers[1], "".join(outputs[0]))
        finally:
            for view in views:
                view.close_terminal()
                view.close()
                view.deleteLater()
            self.application.processEvents()


if __name__ == "__main__":
    unittest.main()
