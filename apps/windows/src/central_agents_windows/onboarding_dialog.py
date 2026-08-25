"""Diálogos de primeiro uso e criação de projetos locais."""

from __future__ import annotations

from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class WelcomeChoice(Enum):
    NONE = auto()
    CREATE = auto()
    OPEN = auto()


class WelcomeDialog(QDialog):
    """Apresenta os dois caminhos essenciais sem exigir conhecimento técnico."""

    def __init__(self, git_available: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._choice = WelcomeChoice.NONE
        self.setWindowTitle("Bem-vindo à Central de Agentes")
        self.setMinimumWidth(560)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 28, 30, 28)
        layout.setSpacing(16)

        title = QLabel("Vamos preparar seu primeiro espaço de trabalho")
        title.setObjectName("dialogTitle")
        description = QLabel(
            "Você pode começar com uma pasta nova, pronta para receber arquivos, "
            "ou abrir um projeto que já existe no computador."
        )
        description.setWordWrap(True)

        self.history_checkbox = QCheckBox(
            "Ativar histórico local e isolamento entre agentes"
        )
        self.history_checkbox.setChecked(git_available)
        self.history_checkbox.setEnabled(git_available)
        if not git_available:
            self.history_checkbox.setText(
                "Histórico local indisponível porque o Git não foi encontrado"
            )

        privacy = QLabel(
            "A criação é feita somente neste computador. Não exige conta no "
            "GitHub e não publica nenhum arquivo."
        )
        privacy.setObjectName("dialogHint")
        privacy.setWordWrap(True)

        create_button = QPushButton("Criar meu primeiro projeto")
        create_button.setObjectName("primaryButton")
        create_button.clicked.connect(self._choose_create)
        open_button = QPushButton("Abrir projeto existente")
        open_button.clicked.connect(self._choose_open)
        later_button = QPushButton("Agora não")
        later_button.clicked.connect(self.reject)

        actions = QHBoxLayout()
        actions.addWidget(create_button)
        actions.addWidget(open_button)
        actions.addStretch()
        actions.addWidget(later_button)

        layout.addWidget(title)
        layout.addWidget(description)
        layout.addWidget(self.history_checkbox)
        layout.addWidget(privacy)
        layout.addLayout(actions)

    @property
    def choice(self) -> WelcomeChoice:
        return self._choice

    @property
    def enable_history(self) -> bool:
        return self.history_checkbox.isChecked() and self.history_checkbox.isEnabled()

    def _choose_create(self) -> None:
        self._choice = WelcomeChoice.CREATE
        self.accept()

    def _choose_open(self) -> None:
        self._choice = WelcomeChoice.OPEN
        self.accept()


class NewProjectDialog(QDialog):
    """Coleta apenas nome, local e preferência de histórico do novo projeto."""

    def __init__(
        self,
        default_location: Path,
        git_available: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Criar projeto")
        self.setMinimumWidth(600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(16)
        introduction = QLabel(
            "Crie uma pasta exclusiva para os arquivos e instruções deste projeto."
        )
        introduction.setWordWrap(True)
        layout.addWidget(introduction)

        form = QFormLayout()
        self.name_input = QLineEdit("Meu projeto")
        self.name_input.selectAll()
        self.location_input = QLineEdit(str(default_location))
        browse_button = QPushButton("Escolher…")
        browse_button.clicked.connect(self._select_location)
        location_row = QHBoxLayout()
        location_row.addWidget(self.location_input, stretch=1)
        location_row.addWidget(browse_button)
        form.addRow("Nome do projeto:", self.name_input)
        form.addRow("Salvar em:", location_row)
        layout.addLayout(form)

        self.history_checkbox = QCheckBox(
            "Ativar histórico local e isolamento entre agentes"
        )
        self.history_checkbox.setChecked(git_available)
        self.history_checkbox.setEnabled(git_available)
        if not git_available:
            self.history_checkbox.setText(
                "Histórico local indisponível porque o Git não foi encontrado"
            )
        layout.addWidget(self.history_checkbox)

        hint = QLabel(
            "Se já existir uma pasta com o mesmo nome, a Central criará outra "
            "com um número no final. Nenhum conteúdo será substituído."
        )
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Criar projeto")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def project_name(self) -> str:
        return self.name_input.text().strip()

    @property
    def location(self) -> Path:
        return Path(self.location_input.text().strip()).expanduser()

    @property
    def enable_history(self) -> bool:
        return self.history_checkbox.isChecked() and self.history_checkbox.isEnabled()

    def _select_location(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            "Escolher local dos projetos",
            self.location_input.text(),
        )
        if selected:
            self.location_input.setText(selected)

    def _validate_and_accept(self) -> None:
        if not self.project_name:
            QMessageBox.warning(self, "Criar projeto", "Informe um nome para o projeto.")
            self.name_input.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        if not self.location_input.text().strip():
            QMessageBox.warning(self, "Criar projeto", "Escolha onde salvar o projeto.")
            self.location_input.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.accept()
