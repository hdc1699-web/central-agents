"""Ponto de entrada da interface nativa para Windows."""

from __future__ import annotations

import sys
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .agent_dialog import AgentDialog
from .agent_profiles import (
    AgentSpec,
    ToolAvailability,
    ToolUnavailableError,
    build_agent_launch,
    detect_tools,
)
from .paths import user_data_dir
from .onboarding_dialog import NewProjectDialog, WelcomeChoice, WelcomeDialog
from .project_creator import ProjectCreationError, ProjectCreator
from .settings_store import AppSettings, SettingsStore
from .terminal_widget import TerminalView
from .tool_setup_dialog import ToolSetupDialog
from .workspace_manager import (
    AgentWorkspace,
    InitializationResult,
    RepositoryInfo,
    WorktreeError,
    WorktreeManager,
)


class MainWindow(QMainWindow):
    """Janela da edição Windows e suas sessões locais de terminal."""

    workspace_prepared = Signal(object, object, object)
    workspace_failed = Signal(object, str)
    repository_initialized = Signal(object)
    repository_initialization_failed = Signal(str)

    def __init__(self, settings_store: SettingsStore | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Central de Agentes para Windows")
        self.setMinimumSize(900, 600)
        self.resize(1100, 720)
        self._selected_project = ""
        self._terminal_counter = 0
        self._terminal_statuses: dict[QWidget, str] = {}
        self._terminal_specs: dict[QWidget, AgentSpec] = {}
        self._terminal_workspaces: dict[QWidget, AgentWorkspace] = {}
        self._pending_agents: dict[str, AgentSpec] = {}
        self._settings_store = settings_store or SettingsStore()
        self._workspace_manager = WorktreeManager()
        self._project_creator = ProjectCreator()
        self._repository_info = RepositoryInfo(False, False)
        self._initializing_repository = False
        self._closing_window = False
        self._needs_onboarding = False
        self.workspace_prepared.connect(self.finish_workspace_preparation)
        self.workspace_failed.connect(self.fail_workspace_preparation)
        self.repository_initialized.connect(self.finish_repository_initialization)
        self.repository_initialization_failed.connect(
            self.fail_repository_initialization
        )

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)

        header = QHBoxLayout()
        title = QLabel("Central de Agentes")
        title.setObjectName("title")
        edition = QLabel("WINDOWS NATIVO  ·  PROTÓTIPO")
        edition.setObjectName("edition")
        edition.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(edition)
        layout.addLayout(header)

        introduction = QLabel(
            "Configure agentes de IA e acompanhe cada sessão diretamente no "
            "Windows, sem depender do Ubuntu ou do WSL."
        )
        introduction.setObjectName("introduction")
        introduction.setWordWrap(True)
        layout.addWidget(introduction)

        project_card = QFrame()
        project_card.setObjectName("card")
        card_layout = QVBoxLayout(project_card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(14)
        card_title = QLabel("Projeto de trabalho")
        card_title.setObjectName("cardTitle")
        self.project_path = QLabel("Nenhuma pasta selecionada")
        self.project_path.setObjectName("path")
        self.project_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.git_status = QLabel("Git será verificado após selecionar a pasta")
        self.git_status.setObjectName("gitStatus")
        self.recent_projects = QComboBox()
        self.recent_projects.setObjectName("recentProjects")
        self.recent_projects.setMinimumWidth(260)
        self.recent_projects.activated.connect(self.open_recent_project)

        self.create_project_button = QPushButton("Criar projeto")
        self.create_project_button.setObjectName("primaryButton")
        self.create_project_button.clicked.connect(self.create_new_project)
        self.select_project_button = QPushButton("Abrir projeto existente")
        self.select_project_button.clicked.connect(self.select_project)
        self.open_folder_button = QPushButton("Abrir no Explorer")
        self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(self.open_project_folder)
        self.tools_button = QPushButton("Ferramentas de IA")
        self.tools_button.clicked.connect(self.open_tool_setup)
        self.initialize_git_button = QPushButton("Ativar histórico local")
        self.initialize_git_button.setVisible(False)
        self.initialize_git_button.clicked.connect(self.initialize_local_history)
        self.open_terminal = QPushButton("Novo agente")
        self.open_terminal.setEnabled(False)
        self.open_terminal.clicked.connect(self.create_agent)
        project_actions = QHBoxLayout()
        project_actions.addWidget(self.create_project_button)
        project_actions.addWidget(self.select_project_button)
        project_actions.addWidget(self.recent_projects, stretch=1)
        workspace_actions = QHBoxLayout()
        workspace_actions.addWidget(self.open_folder_button)
        workspace_actions.addWidget(self.tools_button)
        workspace_actions.addWidget(self.initialize_git_button)
        workspace_actions.addWidget(self.open_terminal)
        workspace_actions.addStretch()
        card_layout.addWidget(card_title)
        card_layout.addWidget(self.project_path)
        card_layout.addWidget(self.git_status)
        card_layout.addLayout(project_actions)
        card_layout.addLayout(workspace_actions)
        layout.addWidget(project_card)

        terminal_card = QFrame()
        terminal_card.setObjectName("card")
        terminal_layout = QVBoxLayout(terminal_card)
        terminal_layout.setContentsMargins(14, 14, 14, 14)
        terminal_layout.setSpacing(10)
        terminal_header = QHBoxLayout()
        self.active_agent_title = QLabel("Sessões de agentes")
        self.active_agent_title.setObjectName("cardTitle")
        self.terminal_status = QLabel("Selecione uma pasta para começar")
        self.terminal_status.setObjectName("terminalStatus")
        self.open_workspace_button = QPushButton("Abrir workspace")
        self.open_workspace_button.setObjectName("compactButton")
        self.open_workspace_button.setEnabled(False)
        self.open_workspace_button.clicked.connect(self.open_active_workspace)
        terminal_header.addWidget(self.active_agent_title)
        terminal_header.addStretch()
        terminal_header.addWidget(self.open_workspace_button)
        terminal_header.addWidget(self.terminal_status)
        terminal_layout.addLayout(terminal_header)

        self.terminal_stack = QStackedWidget()
        self.terminal_placeholder = QLabel(
            "Crie o primeiro agente, escolha sua função e selecione a ferramenta "
            "que será executada neste projeto."
        )
        self.terminal_placeholder.setObjectName("terminalPlaceholder")
        self.terminal_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.terminal_placeholder.setWordWrap(True)
        self.terminal_stack.addWidget(self.terminal_placeholder)

        self.terminal_tabs = QTabWidget()
        self.terminal_tabs.setObjectName("terminalTabs")
        self.terminal_tabs.setTabsClosable(True)
        self.terminal_tabs.setMovable(True)
        self.terminal_tabs.setDocumentMode(True)
        self.terminal_tabs.tabCloseRequested.connect(self.close_terminal)
        self.terminal_tabs.currentChanged.connect(self.terminal_changed)
        self.terminal_tabs.tabBarDoubleClicked.connect(self.rename_terminal)
        self.terminal_stack.addWidget(self.terminal_tabs)
        terminal_layout.addWidget(self.terminal_stack, stretch=1)
        layout.addWidget(terminal_card, stretch=1)

        data_path = QLabel(f"Dados locais: {user_data_dir()}")
        data_path.setObjectName("footer")
        data_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(data_path)

        self.setCentralWidget(root)
        self.setStyleSheet(STYLE)
        self.restore_project()

    def select_project(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            "Selecionar pasta do projeto",
        )
        if selected:
            self.activate_project(selected)

    def show_onboarding_if_needed(self) -> None:
        """Exibe a orientação inicial apenas quando não há projeto recuperável."""

        if not self._needs_onboarding or self._selected_project:
            return
        self._needs_onboarding = False
        dialog = WelcomeDialog(
            git_available=bool(self._workspace_manager.git_executable),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.choice is WelcomeChoice.CREATE:
            self.create_first_project(dialog.enable_history)
        elif dialog.choice is WelcomeChoice.OPEN:
            self.select_project()

    def create_first_project(self, enable_history: bool) -> None:
        self._create_and_activate_project(
            default_projects_directory(),
            "Meu primeiro projeto",
            enable_history=enable_history,
        )

    def create_new_project(self) -> None:
        if self._pending_agents or self._initializing_repository:
            QMessageBox.information(
                self,
                "Preparação em andamento",
                "Aguarde a preparação atual antes de criar outro projeto.",
            )
            return
        dialog = NewProjectDialog(
            default_projects_directory(),
            git_available=bool(self._workspace_manager.git_executable),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if self.terminal_tabs.count() > 0:
            answer = QMessageBox.question(
                self,
                "Criar outro projeto",
                "Criar e abrir outro projeto encerrará os terminais atuais. "
                "Deseja continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.close_all_terminals()
        self._create_and_activate_project(
            dialog.location,
            dialog.project_name,
            enable_history=dialog.enable_history,
        )

    def _create_and_activate_project(
        self,
        base_directory: Path,
        name: str,
        *,
        enable_history: bool,
    ) -> bool:
        try:
            created = self._project_creator.create(base_directory, name)
        except ProjectCreationError as error:
            QMessageBox.warning(self, "Criar projeto", str(error))
            return False
        if not self.activate_project(str(created.path)):
            return False
        self.terminal_status.setText(f"Projeto criado · {created.path.name}")
        if enable_history:
            self.begin_local_history_initialization()
        return True

    def activate_project(self, selected: str, *, persist: bool = True) -> bool:
        """Ativa uma pasta e encerra sessões antigas somente após confirmação."""

        if self._pending_agents or self._initializing_repository:
            QMessageBox.information(
                self,
                "Preparação em andamento",
                "Aguarde a criação do workspace antes de trocar de projeto.",
            )
            return False
        project = Path(selected).expanduser()
        if not project.is_dir():
            QMessageBox.warning(
                self,
                "Pasta indisponível",
                "A pasta escolhida não existe mais ou não pode ser acessada.",
            )
            return False

        project_path = str(project.resolve())
        if project_path == self._selected_project:
            return True
        if self.terminal_tabs.count() > 0:
            answer = QMessageBox.question(
                self,
                "Trocar projeto",
                "Trocar a pasta encerrará os terminais abertos. Deseja continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
            self.close_all_terminals()

        self._selected_project = project_path
        self._needs_onboarding = False
        self.project_path.setText(project_path)
        self.open_terminal.setEnabled(True)
        self.open_folder_button.setEnabled(True)
        self.terminal_status.setText("Pasta pronta · crie um agente")
        self._repository_info = self._workspace_manager.inspect(project_path)
        self.update_repository_status()

        if persist:
            try:
                settings = self._settings_store.remember_project(project_path)
            except OSError:
                settings = self._settings_store.load()
            self.refresh_recent_projects(settings)
        return True

    def update_repository_status(self) -> None:
        repository = self._repository_info
        if repository.is_repository and not repository.has_commits:
            self.git_status.setText(
                "Git detectado · ainda falta criar o primeiro checkpoint local"
            )
            self.git_status.setStyleSheet("color: #f1fa8c;")
            self.initialize_git_button.setText("Criar primeiro checkpoint")
            self.initialize_git_button.setEnabled(True)
            self.initialize_git_button.setVisible(True)
        elif repository.is_repository and repository.has_local_changes:
            self.git_status.setText(
                "Git detectado · existem mudanças locais fora do último commit"
            )
            self.git_status.setStyleSheet("color: #f1fa8c;")
            self.initialize_git_button.setVisible(False)
        elif repository.is_repository:
            self.git_status.setText("Git detectado · pronto para worktrees isolados")
            self.git_status.setStyleSheet("color: #50fa7b;")
            self.initialize_git_button.setVisible(False)
        else:
            self.git_status.setText(
                f"Sem isolamento Git · {repository.error or 'pasta comum'}"
            )
            self.git_status.setStyleSheet("color: #aaa0b8;")
            self.initialize_git_button.setText(
                "Ativar histórico local"
                if repository.git_available
                else "Git indisponível"
            )
            self.initialize_git_button.setEnabled(repository.git_available)
            self.initialize_git_button.setVisible(True)

    def restore_project(self) -> None:
        settings = self._settings_store.load()
        self.refresh_recent_projects(settings)
        candidates = (settings.last_project, *settings.recent_projects)
        seen: set[str] = set()
        for candidate in candidates:
            if not candidate:
                continue
            key = str(Path(candidate).expanduser()).casefold()
            if key in seen:
                continue
            seen.add(key)
            if Path(candidate).is_dir() and self.activate_project(
                candidate,
                persist=False,
            ):
                return
        self._needs_onboarding = True

    def refresh_recent_projects(self, settings: AppSettings) -> None:
        available = [
            item for item in settings.recent_projects if Path(item).is_dir()
        ]
        self.recent_projects.blockSignals(True)
        self.recent_projects.clear()
        self.recent_projects.addItem("Projetos recentes", "")
        for project in available:
            self.recent_projects.addItem(
                f"{Path(project).name}  ·  {project}",
                project,
            )
        self.recent_projects.setCurrentIndex(0)
        self.recent_projects.setEnabled(bool(available))
        self.recent_projects.blockSignals(False)

    def open_recent_project(self, index: int) -> None:
        selected = self.recent_projects.itemData(index)
        self.recent_projects.setCurrentIndex(0)
        if selected:
            self.activate_project(str(selected))

    def open_project_folder(self) -> None:
        if self._selected_project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._selected_project))

    def initialize_local_history(self) -> None:
        if not self._selected_project or self._initializing_repository:
            return
        answer = QMessageBox.question(
            self,
            "Ativar histórico local",
            "A Central criará um repositório Git e um primeiro checkpoint com os "
            "arquivos que não estiverem ignorados. Nada será enviado para a "
            "internet e nenhum GitHub será configurado. Deseja continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self.begin_local_history_initialization()

    def begin_local_history_initialization(self) -> None:
        """Inicia o histórico após uma confirmação já concedida pelo usuário."""

        if not self._selected_project or self._initializing_repository:
            return
        if not self._workspace_manager.git_executable:
            QMessageBox.warning(
                self,
                "Histórico local",
                "O Git não está disponível neste computador.",
            )
            return

        self._initializing_repository = True
        self.create_project_button.setEnabled(False)
        self.select_project_button.setEnabled(False)
        self.recent_projects.setEnabled(False)
        self.initialize_git_button.setEnabled(False)
        self.open_terminal.setEnabled(False)
        self.terminal_status.setText("Criando histórico e primeiro checkpoint…")
        project = self._selected_project
        threading.Thread(
            target=self.prepare_local_history,
            args=(project,),
            name="central-initialize-git",
            daemon=True,
        ).start()

    def prepare_local_history(self, project: str) -> None:
        try:
            result = self._workspace_manager.initialize(project)
        except WorktreeError as error:
            self.repository_initialization_failed.emit(str(error))
            return
        self.repository_initialized.emit(result)

    def finish_repository_initialization(
        self,
        result: InitializationResult,
    ) -> None:
        self._initializing_repository = False
        self._repository_info = result.repository
        self.restore_project_controls()
        self.update_repository_status()
        if self._closing_window:
            return
        self.terminal_status.setText("Histórico local pronto · crie um agente")
        QMessageBox.information(
            self,
            "Histórico local ativado",
            f"Checkpoint {result.commit_hash} criado com {result.files_added} "
            "arquivo(s). Nenhum serviço remoto foi configurado.",
        )

    def fail_repository_initialization(self, message: str) -> None:
        self._initializing_repository = False
        if self._selected_project:
            self._repository_info = self._workspace_manager.inspect(
                self._selected_project
            )
        self.restore_project_controls()
        self.update_repository_status()
        if self._closing_window:
            return
        self.terminal_status.setText("Falha ao criar histórico local")
        QMessageBox.warning(self, "Histórico local", message)

    def restore_project_controls(self) -> None:
        self.create_project_button.setEnabled(True)
        self.select_project_button.setEnabled(True)
        self.recent_projects.setEnabled(self.recent_projects.count() > 1)
        self.open_terminal.setEnabled(bool(self._selected_project))

    def open_tool_setup(self) -> None:
        ToolSetupDialog(detect_tools(), parent=self).exec()

    def create_agent(self) -> None:
        if not self._selected_project:
            return
        availability = detect_tools()
        has_orchestrator = any(
            spec.orchestrator for spec in self._terminal_specs.values()
        )
        dialog = AgentDialog(
            availability,
            allow_orchestrator=not has_orchestrator,
            repository=self._repository_info,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.start_agent(dialog.agent_spec(), availability)

    def start_terminal(self) -> None:
        """Atalho interno e de testes para uma sessão comum de PowerShell."""

        if not self._selected_project:
            return
        self._terminal_counter += 1
        self.start_agent(
            AgentSpec(
                name=f"PowerShell {self._terminal_counter}",
                role="Terminal de apoio",
                tool_id="powershell",
            )
        )

    def start_agent(
        self,
        spec: AgentSpec,
        availability: dict[str, ToolAvailability] | None = None,
    ) -> bool:
        if not self._selected_project:
            return False
        has_orchestrator = any(
            current.orchestrator for current in self._terminal_specs.values()
        ) or any(
            current.orchestrator for current in self._pending_agents.values()
        )
        if spec.orchestrator and has_orchestrator:
            QMessageBox.warning(
                self,
                "Agente principal já definido",
                "Encerre o agente principal atual antes de criar outro orquestrador.",
            )
            return False

        tools = detect_tools() if availability is None else availability
        if spec.use_worktree:
            self._pending_agents[spec.session_id] = spec
            self.terminal_status.setText(
                f"Preparando branch e worktree para {spec.name}…"
            )
            self.open_terminal.setEnabled(False)
            project = self._selected_project
            threading.Thread(
                target=self.prepare_workspace,
                args=(spec, project, tools),
                name=f"central-worktree-{spec.session_id}",
                daemon=True,
            ).start()
            return True

        return self.launch_agent(
            spec,
            AgentWorkspace.shared(self._selected_project),
            tools,
        )

    def prepare_workspace(
        self,
        spec: AgentSpec,
        project: str,
        availability: dict[str, ToolAvailability],
    ) -> None:
        try:
            workspace = self._workspace_manager.prepare(
                project,
                spec.session_id,
                spec.name,
            )
        except WorktreeError as error:
            self.workspace_failed.emit(spec, str(error))
            return
        self.workspace_prepared.emit(spec, workspace, availability)

    def finish_workspace_preparation(
        self,
        spec: AgentSpec,
        workspace: AgentWorkspace,
        availability: dict[str, ToolAvailability],
    ) -> None:
        self._pending_agents.pop(spec.session_id, None)
        self.open_terminal.setEnabled(bool(self._selected_project))
        if self._closing_window:
            return
        self.launch_agent(spec, workspace, availability)

    def fail_workspace_preparation(self, spec: AgentSpec, message: str) -> None:
        self._pending_agents.pop(spec.session_id, None)
        self.open_terminal.setEnabled(bool(self._selected_project))
        if self._closing_window:
            return
        self.terminal_status.setText("Falha ao preparar workspace")
        QMessageBox.warning(self, f"Workspace de {spec.name}", message)

    def launch_agent(
        self,
        spec: AgentSpec,
        workspace: AgentWorkspace,
        availability: dict[str, ToolAvailability],
    ) -> bool:
        try:
            launch = build_agent_launch(
                spec,
                workspace.working_directory,
                availability,
            )
        except ToolUnavailableError as error:
            QMessageBox.warning(self, "Ferramenta indisponível", str(error))
            return False

        environment = dict(launch.environment)
        environment["CENTRAL_AGENT_ORIGINAL_PROJECT"] = str(
            workspace.original_project
        )
        environment["CENTRAL_AGENT_BRANCH"] = workspace.branch
        terminal = TerminalView(
            str(workspace.working_directory),
            command=launch.command,
            environment=environment,
            process_label=launch.process_label,
        )
        self._terminal_statuses[terminal] = "Carregando terminal…"
        self._terminal_specs[terminal] = spec
        self._terminal_workspaces[terminal] = workspace
        terminal.status_changed.connect(
            lambda status, source=terminal: self.update_terminal_status(source, status)
        )
        index = self.terminal_tabs.addTab(terminal, spec.tab_title)
        self.terminal_tabs.setTabToolTip(
            index,
            f"{spec.role}\n{spec.tool.label}\n{workspace.working_directory}"
            + (f"\nBranch: {workspace.branch}" if workspace.branch else ""),
        )
        self.terminal_tabs.setCurrentIndex(index)
        self.terminal_stack.setCurrentWidget(self.terminal_tabs)
        self.terminal_status.setText("Carregando terminal…")
        self.open_workspace_button.setEnabled(True)
        self.update_active_agent(terminal)
        return True

    def update_terminal_status(self, terminal: QWidget, status: str) -> None:
        if terminal not in self._terminal_statuses:
            return
        self._terminal_statuses[terminal] = status
        if self.terminal_tabs.currentWidget() is terminal:
            self.terminal_status.setText(status)

    def terminal_changed(self, index: int) -> None:
        terminal = self.terminal_tabs.widget(index)
        if terminal is not None:
            self.terminal_status.setText(
                self._terminal_statuses.get(terminal, "Terminal ativo")
            )
            self.update_active_agent(terminal)

    def open_active_workspace(self) -> None:
        terminal = self.terminal_tabs.currentWidget()
        workspace = self._terminal_workspaces.get(terminal)
        if workspace is not None:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(workspace.working_directory))
            )

    def update_active_agent(self, terminal: QWidget) -> None:
        spec = self._terminal_specs.get(terminal)
        if spec is None:
            self.active_agent_title.setText("Sessões de agentes")
            return
        hierarchy = "Principal" if spec.orchestrator else "Especialista"
        workspace = self._terminal_workspaces.get(terminal)
        branch = f" · {workspace.branch}" if workspace and workspace.branch else ""
        self.active_agent_title.setText(
            f"{spec.name} · {spec.role} · {hierarchy}{branch}"
        )

    def rename_terminal(self, index: int) -> None:
        if index < 0:
            return
        terminal = self.terminal_tabs.widget(index)
        if terminal is None:
            return
        spec = self._terminal_specs.get(terminal)
        current_name = spec.name if spec else self.terminal_tabs.tabText(index)
        name, accepted = QInputDialog.getText(
            self,
            "Renomear agente",
            "Nome do agente:",
            text=current_name,
        )
        if accepted and name.strip():
            clean_name = name.strip()[:40]
            if spec is None:
                self.terminal_tabs.setTabText(index, clean_name)
                return
            renamed = replace(spec, name=clean_name)
            self._terminal_specs[terminal] = renamed
            self.terminal_tabs.setTabText(index, renamed.tab_title)
            self.update_active_agent(terminal)

    def close_terminal(self, index: int) -> None:
        terminal = self.terminal_tabs.widget(index)
        if terminal is None:
            return
        terminal.close_terminal()
        self._terminal_statuses.pop(terminal, None)
        self._terminal_specs.pop(terminal, None)
        self._terminal_workspaces.pop(terminal, None)
        self.terminal_tabs.removeTab(index)
        terminal.setParent(None)
        terminal.deleteLater()
        if self.terminal_tabs.count() == 0:
            self.terminal_stack.setCurrentWidget(self.terminal_placeholder)
            self.active_agent_title.setText("Sessões de agentes")
            self.open_workspace_button.setEnabled(False)
            self.terminal_status.setText("Pasta pronta · crie um agente")

    def close_all_terminals(self) -> None:
        while self.terminal_tabs.count() > 0:
            self.close_terminal(0)

    def closeEvent(self, event) -> None:
        self._closing_window = True
        self.close_all_terminals()
        super().closeEvent(event)


STYLE = """
QMainWindow, QWidget {
    background: #14111f;
    color: #f3efff;
    font-family: "Segoe UI";
    font-size: 14px;
}
QLabel#title {
    color: #ffffff;
    font-size: 30px;
    font-weight: 700;
}
QLabel#edition {
    background: #2b2242;
    border: 1px solid #8067c7;
    border-radius: 12px;
    color: #bda8ff;
    font-size: 11px;
    font-weight: 700;
    padding: 7px 12px;
}
QLabel#introduction {
    color: #c9c1da;
    font-size: 16px;
}
QLabel#dialogTitle {
    color: #ffffff;
    font-size: 21px;
    font-weight: 700;
}
QLabel#dialogHint {
    color: #aaa0b8;
    font-size: 12px;
}
QFrame#card {
    background: #201a31;
    border: 1px solid #45385f;
    border-radius: 12px;
}
QFrame#toolCard {
    background: #191425;
    border: 1px solid #45385f;
    border-radius: 9px;
}
QLabel#cardTitle {
    color: #ffffff;
    font-size: 18px;
    font-weight: 650;
}
QLabel#toolName {
    color: #ffffff;
    font-size: 15px;
    font-weight: 700;
}
QLabel#toolSummary {
    font-size: 13px;
    font-weight: 650;
}
QLabel#path {
    background: #151120;
    border: 1px solid #3d3253;
    border-radius: 7px;
    color: #bfb5d3;
    padding: 10px;
}
QPushButton#primaryButton {
    background: #ff4fa3;
    border: 0;
    border-radius: 8px;
    color: #1a0c14;
    font-weight: 700;
    padding: 10px 18px;
}
QPushButton#primaryButton:hover {
    background: #ff73b5;
}
QPushButton#primaryButton:pressed {
    background: #e83c91;
}
QPushButton {
    background: #30283f;
    border: 1px solid #59476f;
    border-radius: 8px;
    color: #eee8f8;
    font-weight: 650;
    padding: 10px 18px;
}
QPushButton:hover {
    background: #403450;
}
QPushButton:disabled {
    background: #24202c;
    border-color: #393242;
    color: #6e6778;
}
QPushButton#compactButton {
    font-size: 12px;
    padding: 6px 10px;
}
QComboBox {
    background: #151120;
    border: 1px solid #59476f;
    border-radius: 8px;
    color: #eee8f8;
    padding: 9px 12px;
}
QComboBox:hover {
    border-color: #8067c7;
}
QComboBox:disabled {
    border-color: #393242;
    color: #6e6778;
}
QComboBox QAbstractItemView {
    background: #201a31;
    border: 1px solid #59476f;
    color: #eee8f8;
    selection-background-color: #5a467c;
}
QLineEdit {
    background: #151120;
    border: 1px solid #59476f;
    border-radius: 7px;
    color: #eee8f8;
    padding: 9px 11px;
}
QLineEdit:focus {
    border-color: #ff4fa3;
}
QCheckBox {
    color: #d8d0e7;
    spacing: 8px;
}
QTabWidget#terminalTabs::pane {
    background: #0e0c16;
    border: 1px solid #312940;
    border-radius: 8px;
    top: -1px;
}
QTabBar::tab {
    background: #171321;
    border: 1px solid #312940;
    color: #aaa0b8;
    min-width: 120px;
    padding: 9px 14px;
}
QTabBar::tab:selected {
    background: #2b2242;
    border-bottom-color: #ff4fa3;
    color: #ffffff;
}
QTabBar::tab:hover {
    background: #352a49;
}
QLabel#terminalStatus {
    color: #8be9fd;
    font-size: 12px;
}
QLabel#terminalPlaceholder {
    background: #0e0c16;
    border: 1px solid #312940;
    border-radius: 8px;
    color: #81778f;
    font-size: 15px;
    padding: 30px;
}
QLabel#footer {
    color: #827891;
    font-size: 12px;
}
"""


def default_projects_directory() -> Path:
    """Usa a pasta Documentos configurada pelo Windows, inclusive no OneDrive."""

    documents = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DocumentsLocation
    )
    root = Path(documents) if documents else Path.home() / "Documents"
    return root / "Central de Agentes" / "Projetos"


def main() -> int:
    if sys.platform != "win32":
        print("Esta aplicação deve ser executada diretamente no Windows.", file=sys.stderr)
        return 1

    application = QApplication(sys.argv)
    application.setApplicationName("Central de Agentes")
    application.setApplicationVersion(__version__)
    window = MainWindow()
    window.show()
    QTimer.singleShot(0, window.show_onboarding_if_needed)
    return application.exec()
