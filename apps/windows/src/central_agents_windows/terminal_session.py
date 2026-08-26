"""Sessão de pseudoterminal do Windows baseada em ConPTY."""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot
from winpty import PtyProcess


class ConPtySession(QObject):
    """Executa um processo de console e encaminha entrada e saída ao Qt."""

    output = Signal(str)
    started = Signal()
    stopped = Signal(int)
    failed = Signal(str)

    def __init__(
        self,
        command: Sequence[str] | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._command = list(command) if command else self.default_command()
        self._environment = dict(environment or {})
        self._process: PtyProcess | None = None
        self._reader: threading.Thread | None = None
        self._closing = threading.Event()
        self._lock = threading.RLock()

    @staticmethod
    def default_command() -> list[str]:
        executable = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
        if executable is None:
            executable = str(
                Path(os.environ.get("SystemRoot", r"C:\Windows"))
                / "System32"
                / "WindowsPowerShell"
                / "v1.0"
                / "powershell.exe"
            )
        return [executable, "-NoLogo"]

    @property
    def running(self) -> bool:
        with self._lock:
            process = self._process
            return bool(process and process.isalive())

    @Slot(str, int, int)
    def start(self, cwd: str, columns: int = 100, rows: int = 30) -> None:
        with self._lock:
            if self._process and self._process.isalive():
                return

            environment = os.environ.copy()
            environment.update(self._environment)
            environment["TERM"] = "xterm-256color"
            environment["COLORTERM"] = "truecolor"
            self._closing.clear()
            try:
                self._process = PtyProcess.spawn(
                    self._command,
                    cwd=cwd,
                    env=environment,
                    dimensions=(max(2, rows), max(2, columns)),
                )
            except (FileNotFoundError, OSError, RuntimeError) as error:
                self._process = None
                self.failed.emit(f"Não foi possível iniciar o PowerShell: {error}")
                return

            self._reader = threading.Thread(
                target=self._read_output,
                name="central-agents-conpty-reader",
                daemon=True,
            )
            self._reader.start()
        self.started.emit()

    def _read_output(self) -> None:
        process = self._process
        if process is None:
            return

        try:
            while not self._closing.is_set():
                try:
                    data = process.read()
                except EOFError:
                    break
                if data:
                    self.output.emit(data)
                if not process.isalive() and not data:
                    break
        except (OSError, RuntimeError) as error:
            if not self._closing.is_set():
                self.failed.emit(f"A leitura do terminal foi interrompida: {error}")
        finally:
            try:
                exit_status = process.exitstatus
            except (OSError, RuntimeError):
                exit_status = -1
            self.stopped.emit(exit_status if exit_status is not None else 0)

    @Slot(str)
    def write(self, data: str) -> None:
        with self._lock:
            process = self._process
            if not process or not process.isalive():
                return
            try:
                process.write(data)
            except (EOFError, OSError, RuntimeError) as error:
                self.failed.emit(f"Não foi possível enviar dados ao terminal: {error}")

    @Slot(int, int)
    def resize(self, columns: int, rows: int) -> None:
        with self._lock:
            process = self._process
            if not process or not process.isalive():
                return
            try:
                process.setwinsize(max(2, rows), max(2, columns))
            except (OSError, RuntimeError):
                return

    @Slot()
    def stop(self) -> None:
        self._closing.set()
        with self._lock:
            process = self._process
            self._process = None
        if not process:
            return
        try:
            process.close(force=True)
        except (EOFError, OSError, RuntimeError):
            pass
