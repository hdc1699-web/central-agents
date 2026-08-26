"""Diagnóstico compreensível das ferramentas usadas pelos agentes."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .agent_profiles import TOOLS, ToolAvailability, detect_tools


@dataclass(frozen=True, slots=True)
class ToolGuide:
    explanation: str
    documentation_url: str


TOOL_GUIDES = {
    "codex": ToolGuide(
        "Exige a CLI externa do Codex. O aplicativo gráfico do Codex, sozinho, "
        "não disponibiliza esse comando para outros programas.",
        "https://developers.openai.com/codex/cli",
    ),
    "claude": ToolGuide(
        "Exige o Claude Code configurado para Windows e uma conta compatível.",
        "https://docs.anthropic.com/en/docs/claude-code/getting-started",
    ),
    "gemini": ToolGuide(
        "Exige a ferramenta de terminal atual do Google e uma autenticação "
        "compatível com a conta escolhida.",
        "https://github.com/google-gemini/gemini-cli/blob/main/docs/get-started/index.md",
    ),
    "powershell": ToolGuide(
        "Terminal local do Windows. Ele funciona sem conta de IA e é útil para testes.",
        "https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows",
    ),
}


class ToolSetupDialog(QDialog):
    """Mostra o que foi detectado sem instalar ou autenticar em nome do usuário."""

    def __init__(
        self,
        availability: Mapping[str, ToolAvailability],
        parent: QWidget | None = None,
        *,
        detector: Callable[[], dict[str, ToolAvailability]] = detect_tools,
    ) -> None:
        super().__init__(parent)
        self._detector = detector
        self._availability = dict(availability)
        self._status_labels: dict[str, QLabel] = {}
        self._path_labels: dict[str, QLabel] = {}
        self.setWindowTitle("Ferramentas de IA")
        self.setMinimumSize(680, 540)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(14)

        title = QLabel("Ferramentas disponíveis neste computador")
        title.setObjectName("dialogTitle")
        description = QLabel(
            "A Central inicia ferramentas de terminal instaladas no Windows. Ela "
            "não utiliza automaticamente os aplicativos gráficos e não lê nem "
            "armazena senhas, tokens ou chaves."
        )
        description.setWordWrap(True)
        self.summary = QLabel()
        self.summary.setObjectName("toolSummary")
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addWidget(self.summary)

        for tool in TOOLS:
            guide = TOOL_GUIDES[tool.id]
            card = QFrame()
            card.setObjectName("toolCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(16, 13, 16, 13)
            card_layout.setSpacing(6)

            heading = QHBoxLayout()
            name = QLabel(f"{tool.icon}  {tool.label}")
            name.setObjectName("toolName")
            status = QLabel()
            status.setAlignment(Qt.AlignmentFlag.AlignRight)
            self._status_labels[tool.id] = status
            heading.addWidget(name)
            heading.addStretch()
            heading.addWidget(status)

            explanation = QLabel(guide.explanation)
            explanation.setWordWrap(True)
            explanation.setObjectName("dialogHint")
            path = QLabel()
            path.setWordWrap(True)
            path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._path_labels[tool.id] = path
            documentation = QPushButton("Abrir guia oficial")
            documentation.setObjectName("compactButton")
            documentation.clicked.connect(
                lambda _checked=False, url=guide.documentation_url: (
                    QDesktopServices.openUrl(QUrl(url))
                )
            )
            guide_row = QHBoxLayout()
            guide_row.addWidget(path, stretch=1)
            guide_row.addWidget(documentation)

            card_layout.addLayout(heading)
            card_layout.addWidget(explanation)
            card_layout.addLayout(guide_row)
            layout.addWidget(card)

        note = QLabel(
            "Depois de instalar uma CLI, abra-a uma vez e conclua o login indicado "
            "pelo fornecedor. Em seguida, volte aqui e atualize a verificação; não "
            "é necessário reiniciar a Central."
        )
        note.setObjectName("dialogHint")
        note.setWordWrap(True)
        layout.addWidget(note)

        actions = QHBoxLayout()
        self.refresh_button = QPushButton("Atualizar verificação")
        self.refresh_button.setObjectName("primaryButton")
        self.refresh_button.clicked.connect(self.refresh)
        close_button = QPushButton("Fechar")
        close_button.clicked.connect(self.accept)
        actions.addWidget(self.refresh_button)
        actions.addStretch()
        actions.addWidget(close_button)
        layout.addLayout(actions)
        self.update_availability(self._availability)

    def update_availability(
        self,
        availability: Mapping[str, ToolAvailability],
    ) -> None:
        self._availability = dict(availability)
        ai_tools_available = 0
        for tool in TOOLS:
            detected = self._availability.get(tool.id)
            available = bool(detected and detected.available)
            if available and tool.id != "powershell":
                ai_tools_available += 1
            status = self._status_labels[tool.id]
            path = self._path_labels[tool.id]
            if available:
                status.setText("CLI detectada" if tool.id != "powershell" else "Disponível")
                status.setStyleSheet("color: #50fa7b; font-weight: 700;")
                path.setText(f"Local: {detected.executable}")
            else:
                status.setText("Não detectada")
                status.setStyleSheet("color: #ff8097; font-weight: 700;")
                path.setText("Instale a CLI externa e volte para verificar.")
        if ai_tools_available:
            self.summary.setText(
                f"{ai_tools_available} ferramenta(s) de IA detectada(s). "
                "O login será confirmado ao iniciar uma sessão."
            )
            self.summary.setStyleSheet("color: #8be9fd;")
        else:
            self.summary.setText(
                "Nenhuma CLI de IA foi detectada. O PowerShell continua disponível para testes."
            )
            self.summary.setStyleSheet("color: #f1fa8c;")

    def refresh(self) -> None:
        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("Verificando…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.update_availability(self._detector())
        finally:
            QApplication.restoreOverrideCursor()
            self.refresh_button.setText("Atualizar verificação")
            self.refresh_button.setEnabled(True)
