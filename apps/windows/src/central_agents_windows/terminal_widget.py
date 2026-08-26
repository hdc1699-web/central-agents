"""Componente visual que conecta xterm.js ao processo ConPTY."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib.resources import files

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView

from .terminal_session import ConPtySession


class TerminalBridge(QObject):
    """API pequena exposta ao JavaScript pelo Qt WebChannel."""

    output = Signal(str)
    notice = Signal(str)
    status_changed = Signal(str)

    def __init__(
        self,
        working_directory: str,
        command: Sequence[str] | None = None,
        environment: Mapping[str, str] | None = None,
        process_label: str = "PowerShell",
    ) -> None:
        super().__init__()
        self._working_directory = working_directory
        self._process_label = process_label
        self._ready = False
        self._session = ConPtySession(command, environment)
        self._session.output.connect(self.output)
        self._session.started.connect(
            lambda: self.status_changed.emit(f"{self._process_label} ativo · ConPTY")
        )
        self._session.stopped.connect(self._process_stopped)
        self._session.failed.connect(self._process_failed)

    @Slot(int, int)
    def ready(self, columns: int, rows: int) -> None:
        if self._ready:
            return
        self._ready = True
        self.status_changed.emit("Iniciando PowerShell…")
        self._session.start(self._working_directory, columns, rows)

    @Slot(str)
    def write(self, data: str) -> None:
        self._session.write(data)

    @Slot(int, int)
    def resize(self, columns: int, rows: int) -> None:
        self._session.resize(columns, rows)

    @Slot()
    def close(self) -> None:
        self._session.stop()

    def _process_stopped(self, exit_status: int) -> None:
        self.status_changed.emit(
            f"{self._process_label} encerrado · código {exit_status}"
        )
        self.notice.emit("Sessão encerrada. Use o botão acima para iniciar novamente.")

    def _process_failed(self, message: str) -> None:
        self.status_changed.emit(f"Falha ao iniciar {self._process_label}")
        self.notice.emit(message)


class TerminalView(QWebEngineView):
    """Página local do xterm.js e seu canal de comunicação com Python."""

    status_changed = Signal(str)

    def __init__(
        self,
        working_directory: str,
        command: Sequence[str] | None = None,
        environment: Mapping[str, str] | None = None,
        process_label: str = "PowerShell",
    ) -> None:
        super().__init__()
        self.setMinimumHeight(300)
        self._bridge = TerminalBridge(
            working_directory,
            command,
            environment,
            process_label,
        )
        self._bridge.status_changed.connect(self.status_changed)
        self._channel = QWebChannel(self.page())
        self._channel.registerObject("terminalBridge", self._bridge)
        self.page().setWebChannel(self._channel)

        html_file = files("central_agents_windows.resources").joinpath(
            "terminal.html"
        )
        self.setUrl(QUrl.fromLocalFile(str(html_file)))

    def close_terminal(self) -> None:
        self._bridge.close()
