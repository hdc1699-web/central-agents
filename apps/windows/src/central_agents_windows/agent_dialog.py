"""Diálogo para criar um agente da edição Windows."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

from .agent_profiles import (
    ROLE_PRESETS,
    TOOLS,
    AgentSpec,
    ToolAvailability,
    models_for_tool,
)
from .workspace_manager import RepositoryInfo


class AgentDialog(QDialog):
    """Coleta somente os campos necessários para iniciar uma sessão."""

    def __init__(
        self,
        availability: Mapping[str, ToolAvailability],
        *,
        allow_orchestrator: bool,
        repository: RepositoryInfo,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Novo agente")
        self.setMinimumWidth(560)
        self._availability = availability

        layout = QVBoxLayout(self)
        introduction = QLabel(
            "Defina quem é o agente, sua responsabilidade e qual ferramenta será usada."
        )
        introduction.setWordWrap(True)
        layout.addWidget(introduction)

        form = QFormLayout()
        form.setSpacing(12)
        self.name = QLineEdit("Agente principal" if allow_orchestrator else "Novo agente")
        self.name.setMaxLength(40)
        self.role = QComboBox()
        self.role.setEditable(True)
        self.role.addItems(ROLE_PRESETS)
        self.role.setCurrentText("Orquestrador" if allow_orchestrator else "Agente geral")
        self.tool = QComboBox()
        for definition in TOOLS:
            detected = availability[definition.id]
            suffix = "CLI detectada" if detected.available else "não detectada"
            self.tool.addItem(f"{definition.icon}  {definition.label} · {suffix}", definition.id)
            if not detected.available:
                self.tool.model().item(self.tool.count() - 1).setEnabled(False)
        self._select_default_tool()

        self.model = QComboBox()
        self.model.setMinimumContentsLength(28)
        self.model_status = QLabel()
        self.model_status.setWordWrap(True)
        self.model_status.setObjectName("modelStatus")
        self.tool.currentIndexChanged.connect(self.update_tool_selection)
        self.model.currentIndexChanged.connect(self.update_model_status)
        self.orchestrator = QCheckBox("Agente principal (orquestrador)")
        self.orchestrator.setChecked(allow_orchestrator)
        self.orchestrator.setEnabled(allow_orchestrator)
        self.use_worktree = QCheckBox("Criar branch e worktree exclusivos")
        can_isolate = repository.is_repository and repository.has_commits
        self.use_worktree.setChecked(can_isolate)
        self.use_worktree.setEnabled(can_isolate)
        self.mission = QPlainTextEdit()
        self.mission.setPlaceholderText(
            "Descreva a primeira tarefa. Se ficar vazio, o agente aguardará instruções."
        )
        self.mission.setMaximumHeight(110)
        self.tool_status = QLabel()
        self.tool_status.setWordWrap(True)
        self.tool_status.setObjectName("toolStatus")
        self.workspace_status = QLabel()
        self.workspace_status.setWordWrap(True)
        self.workspace_status.setObjectName("workspaceStatus")
        if repository.is_repository and not repository.has_commits:
            self.workspace_status.setText(
                "O repositório ainda não possui checkpoint. Ative o histórico "
                "local antes de criar worktrees."
            )
            self.workspace_status.setStyleSheet("color: #f1fa8c;")
        elif repository.is_repository and repository.has_local_changes:
            self.workspace_status.setText(
                "O projeto possui mudanças não commitadas. O worktree será criado "
                "a partir do último commit e não incluirá essas mudanças."
            )
            self.workspace_status.setStyleSheet("color: #f1fa8c;")
        elif repository.is_repository:
            self.workspace_status.setText(
                "Cada agente trabalhará em uma branch separada, reduzindo conflitos."
            )
            self.workspace_status.setStyleSheet("color: #8be9fd;")
        else:
            self.workspace_status.setText(
                repository.error or "A pasta não permite isolamento por worktree."
            )
            self.workspace_status.setStyleSheet("color: #aaa0b8;")

        form.addRow("Nome", self.name)
        form.addRow("Função", self.role)
        form.addRow("Ferramenta", self.tool)
        form.addRow("Modelo", self.model)
        form.addRow("Sobre o modelo", self.model_status)
        form.addRow("Hierarquia", self.orchestrator)
        form.addRow("Isolamento Git", self.use_worktree)
        form.addRow("Workspace", self.workspace_status)
        form.addRow("Missão inicial", self.mission)
        form.addRow("Disponibilidade", self.tool_status)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Iniciar agente")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.update_tool_selection()

    def _select_default_tool(self) -> None:
        preferred = next(
            (
                tool_id
                for tool_id in ("codex", "claude", "gemini", "powershell")
                if self._availability[tool_id].available
            ),
            "powershell",
        )
        self.tool.setCurrentIndex(self.tool.findData(preferred))

    def update_tool_status(self) -> None:
        tool_id = self.tool.currentData()
        detected = self._availability.get(tool_id)
        if detected and detected.executable:
            self.tool_status.setText(
                f"CLI detectada: {detected.executable}. "
                "O login será confirmado ao abrir a sessão."
            )
            self.tool_status.setStyleSheet("color: #50fa7b;")
        else:
            self.tool_status.setText(
                "CLI não encontrada no PATH do Windows. Consulte Ferramentas de IA."
            )
            self.tool_status.setStyleSheet("color: #ff8097;")

    def update_tool_selection(self) -> None:
        self.update_tool_status()
        self.update_model_options()

    def update_model_options(self) -> None:
        tool_id = self.tool.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        if tool_id == "powershell":
            self.model.addItem("Não se aplica ao PowerShell", "")
            self.model.setEnabled(False)
        else:
            self.model.setEnabled(True)
            self.model.addItem("Padrão da ferramenta · recomendado", "")
            self.model.setItemData(
                0,
                "A própria CLI selecionará um modelo liberado para sua conta.",
                Qt.ItemDataRole.ToolTipRole,
            )
            for option in models_for_tool(str(tool_id)):
                self.model.addItem(option.label, option.id)
                self.model.setItemData(
                    self.model.count() - 1,
                    option.description,
                    Qt.ItemDataRole.ToolTipRole,
                )
        self.model.setCurrentIndex(0)
        self.model.blockSignals(False)
        self.update_model_status()

    def update_model_status(self) -> None:
        tool_id = self.tool.currentData()
        if tool_id == "powershell":
            self.model_status.setText("O PowerShell é um terminal local e não usa IA.")
            self.model_status.setStyleSheet("color: #aaa0b8;")
            return
        selected = str(self.model.currentData() or "")
        if not selected:
            self.model_status.setText(
                "A CLI escolherá um modelo compatível com sua conta. Esta é a "
                "opção recomendada para a maioria dos usuários."
            )
            self.model_status.setStyleSheet("color: #8be9fd;")
            return
        option = next(
            (item for item in models_for_tool(str(tool_id)) if item.id == selected),
            None,
        )
        description = option.description if option else "Modelo selecionado manualmente."
        self.model_status.setText(
            f"{description} A disponibilidade final depende da sua conta."
        )
        self.model_status.setStyleSheet("color: #f1fa8c;")

    def accept(self) -> None:
        if not self.name.text().strip() or not self.role.currentText().strip():
            QMessageBox.warning(
                self,
                "Dados incompletos",
                "Informe o nome e a função do agente.",
            )
            return
        detected = self._availability.get(self.tool.currentData())
        if detected is None or not detected.available:
            QMessageBox.warning(
                self,
                "Ferramenta indisponível",
                "Escolha uma ferramenta instalada antes de iniciar o agente.",
            )
            return
        super().accept()

    def agent_spec(self) -> AgentSpec:
        return AgentSpec(
            name=self.name.text().strip(),
            role=self.role.currentText().strip(),
            tool_id=self.tool.currentData(),
            mission=self.mission.toPlainText().strip(),
            model=str(self.model.currentData() or ""),
            orchestrator=self.orchestrator.isChecked(),
            use_worktree=self.use_worktree.isChecked(),
        )
