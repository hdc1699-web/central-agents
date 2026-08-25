"""Definições de agentes e comandos compatíveis com o Windows."""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    id: str
    label: str
    commands: tuple[str, ...]
    icon: str


@dataclass(frozen=True, slots=True)
class ModelOption:
    """Modelo aceito pela CLI, com um rótulo compreensível para a interface."""

    id: str
    label: str
    description: str


TOOLS: tuple[ToolDefinition, ...] = (
    ToolDefinition("codex", "OpenAI Codex", ("codex.cmd", "codex.exe", "codex"), "⌘"),
    ToolDefinition("claude", "Claude Code", ("claude.cmd", "claude.exe", "claude"), "AI"),
    ToolDefinition(
        "gemini",
        "Google Gemini",
        ("agy.cmd", "agy.exe", "agy", "gemini.cmd", "gemini.exe", "gemini"),
        "✦",
    ),
    ToolDefinition("powershell", "PowerShell", ("pwsh.exe", "powershell.exe"), ">_"),
)
TOOLS_BY_ID = {tool.id: tool for tool in TOOLS}

# A opção vazia continua sendo a mais segura: cada fornecedor escolhe um modelo
# compatível com a conta. Os itens abaixo são atalhos documentados pelas CLIs.
MODEL_OPTIONS_BY_TOOL: dict[str, tuple[ModelOption, ...]] = {
    "codex": (
        ModelOption(
            "gpt-5.6-sol",
            "5.6 Sol · mais capacidade",
            "Indicado para trabalho complexo, aberto e que exige mais análise.",
        ),
        ModelOption(
            "gpt-5.6-terra",
            "5.6 Terra · equilibrado",
            "Modelo versátil para desenvolvimento e tarefas cotidianas.",
        ),
        ModelOption(
            "gpt-5.6-luna",
            "5.6 Luna · rápido e econômico",
            "Indicado para tarefas claras, repetíveis e de menor complexidade.",
        ),
        ModelOption(
            "gpt-5.3-codex-spark",
            "5.3 Codex Spark · prévia Pro",
            "Modelo de texto muito rápido, disponível somente para contas compatíveis.",
        ),
    ),
    "claude": (
        ModelOption(
            "sonnet",
            "Sonnet · equilibrado",
            "Alias da versão Sonnet atual disponibilizada pelo Claude Code.",
        ),
        ModelOption(
            "opus",
            "Opus · maior capacidade",
            "Alias da versão Opus atual, voltada a tarefas mais exigentes.",
        ),
    ),
    "gemini": (
        ModelOption(
            "gemini-3-pro-preview",
            "Gemini 3 Pro · prévia",
            "Modelo de maior raciocínio; o acesso à prévia depende da conta.",
        ),
        ModelOption(
            "gemini-3-flash-preview",
            "Gemini 3 Flash · prévia",
            "Alternativa rápida da família Gemini 3, quando disponível.",
        ),
        ModelOption(
            "gemini-2.5-pro",
            "Gemini 2.5 Pro",
            "Modelo voltado a tarefas complexas e de múltiplas etapas.",
        ),
        ModelOption(
            "gemini-2.5-flash",
            "Gemini 2.5 Flash",
            "Modelo rápido para tarefas mais diretas.",
        ),
    ),
    "powershell": (),
}


def models_for_tool(tool_id: str) -> tuple[ModelOption, ...]:
    """Retorna somente os modelos pertinentes à ferramenta escolhida."""

    return MODEL_OPTIONS_BY_TOOL.get(tool_id, ())

ROLE_PRESETS = (
    "Orquestrador",
    "Arquiteto de Software",
    "Engenheiro Full-Stack",
    "Revisor QA / Segurança",
    "Especialista DevOps",
    "Agente geral",
)


@dataclass(frozen=True, slots=True)
class ToolAvailability:
    tool: ToolDefinition
    executable: str | None

    @property
    def available(self) -> bool:
        return self.executable is not None


@dataclass(frozen=True, slots=True)
class AgentSpec:
    name: str
    role: str
    tool_id: str
    mission: str = ""
    model: str = ""
    orchestrator: bool = False
    use_worktree: bool = False
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])

    @property
    def tool(self) -> ToolDefinition:
        return TOOLS_BY_ID[self.tool_id]

    @property
    def tab_title(self) -> str:
        prefix = "★" if self.orchestrator else "◆"
        return f"{prefix} {self.name} · {self.tool.label}"


@dataclass(frozen=True, slots=True)
class AgentLaunch:
    command: tuple[str, ...]
    environment: Mapping[str, str]
    process_label: str


class ToolUnavailableError(RuntimeError):
    """A ferramenta escolhida não está disponível no PATH do Windows."""


def detect_tools(
    which: Callable[[str], str | None] | None = None,
    probe: Callable[[str], bool] | None = None,
    environment: Mapping[str, str] | None = None,
) -> dict[str, ToolAvailability]:
    checker = _probe_executable if probe is None else probe
    variables = os.environ if environment is None else environment
    result: dict[str, ToolAvailability] = {}
    for tool in TOOLS:
        executable = None
        for candidate in _tool_candidates(tool, which, variables):
            if _is_packaged_codex_binary(tool.id, candidate):
                continue
            if tool.id == "powershell" or checker(candidate):
                executable = candidate
                break
        result[tool.id] = ToolAvailability(tool, executable)
    return result


def _tool_candidates(
    tool: ToolDefinition,
    finder: Callable[[str], str | None] | None,
    environment: Mapping[str, str],
) -> Iterator[str]:
    """Gera candidatos sem depender apenas do PATH herdado pelo processo."""

    if finder is not None:
        for command in tool.commands:
            candidate = finder(command)
            if candidate:
                yield candidate
        return

    seen: set[str] = set()
    for candidate in _known_installation_candidates(tool.id, environment):
        if candidate.is_file() and _remember_candidate(candidate, seen):
            yield str(candidate)

    # Consultar cada pasta separadamente permite continuar a busca quando um
    # alias do aplicativo gráfico aparece antes da CLI real no PATH.
    for directory in _refreshed_search_directories(environment):
        for command in tool.commands:
            candidate = shutil.which(command, path=directory)
            if candidate and _remember_candidate(Path(candidate), seen):
                yield candidate


def _known_installation_candidates(
    tool_id: str,
    environment: Mapping[str, str],
) -> tuple[Path, ...]:
    """Locais comuns usados por instaladores nativos e pacotes npm no Windows."""

    local_app_data = Path(environment.get("LOCALAPPDATA", ""))
    app_data = Path(environment.get("APPDATA", ""))
    user_profile = Path(environment.get("USERPROFILE", ""))
    candidates = {
        "codex": (
            local_app_data / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe",
            app_data / "npm" / "codex.cmd",
        ),
        "claude": (
            user_profile / ".local" / "bin" / "claude.exe",
            app_data / "npm" / "claude.cmd",
        ),
        "gemini": (
            app_data / "npm" / "agy.cmd",
            app_data / "npm" / "gemini.cmd",
        ),
    }
    return candidates.get(tool_id, ())


def _refreshed_search_directories(
    environment: Mapping[str, str],
) -> tuple[str, ...]:
    """Combina o PATH do processo com os valores atuais salvos pelo Windows."""

    values = [environment.get("PATH", ""), *_persistent_windows_paths()]
    directories: list[str] = []
    seen: set[str] = set()
    for value in values:
        for raw_directory in value.split(os.pathsep):
            directory = _expand_windows_variables(raw_directory.strip(), environment)
            if not directory:
                continue
            normalized = os.path.normcase(os.path.abspath(directory))
            if normalized in seen:
                continue
            seen.add(normalized)
            directories.append(directory)
    return tuple(directories)


def _persistent_windows_paths() -> tuple[str, ...]:
    """Lê os PATHs atuais do usuário e do computador diretamente do Registro."""

    try:
        import winreg
    except ImportError:
        return ()

    locations = (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        ),
    )
    values: list[str] = []
    for root, key_name in locations:
        try:
            with winreg.OpenKey(root, key_name) as key:
                value, _value_type = winreg.QueryValueEx(key, "Path")
        except OSError:
            continue
        if isinstance(value, str) and value:
            values.append(value)
    return tuple(values)


def _expand_windows_variables(
    value: str,
    environment: Mapping[str, str],
) -> str:
    """Expande variáveis no formato %NOME% sem alterar o ambiente do aplicativo."""

    expanded = value
    for name, replacement in environment.items():
        expanded = expanded.replace(f"%{name}%", replacement)
        expanded = expanded.replace(f"%{name.lower()}%", replacement)
        expanded = expanded.replace(f"%{name.upper()}%", replacement)
    return expanded


def _remember_candidate(candidate: Path, seen: set[str]) -> bool:
    normalized = os.path.normcase(os.path.abspath(str(candidate)))
    if normalized in seen:
        return False
    seen.add(normalized)
    return True


def _is_packaged_codex_binary(tool_id: str, candidate: str) -> bool:
    """Ignora o binário privado incluído no aplicativo gráfico do Codex."""

    normalized = candidate.replace("/", "\\").casefold()
    return (
        tool_id == "codex"
        and "\\windowsapps\\openai.codex_" in normalized
        and "\\app\\resources\\codex" in normalized
    )


def _probe_executable(executable: str) -> bool:
    """Confirma que uma CLI responde, sem abrir janela ou iniciar uma sessão."""

    try:
        command = _windows_command((executable, "--version"))
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def build_initial_prompt(spec: AgentSpec, project: str | Path) -> str:
    hierarchy = (
        "Você é o agente principal e coordenará os demais agentes desta sessão."
        if spec.orchestrator
        else "Você é um agente especialista e deve manter o trabalho dentro da sua função."
    )
    mission = spec.mission.strip() or "Aguarde a próxima instrução do usuário."
    return (
        "Você está sendo iniciado pela Central de Agentes para Windows.\n"
        f"Seu nome na equipe é: {spec.name}.\n"
        f"Sua função é: {spec.role}.\n"
        f"{hierarchy}\n"
        f"Pasta do projeto: {Path(project).resolve()}.\n"
        f"Missão inicial: {mission}"
    )


def build_agent_launch(
    spec: AgentSpec,
    project: str | Path,
    availability: Mapping[str, ToolAvailability] | None = None,
    environment: Mapping[str, str] | None = None,
) -> AgentLaunch:
    tools = detect_tools() if availability is None else availability
    detected = tools.get(spec.tool_id)
    if detected is None or not detected.executable:
        raise ToolUnavailableError(
            f"{spec.tool.label} não foi encontrado no Windows. Instale a ferramenta "
            "ou escolha PowerShell."
        )

    executable = detected.executable
    if spec.tool_id == "powershell":
        arguments = [executable, "-NoLogo"]
    else:
        arguments = [executable]
        if spec.tool_id == "codex":
            arguments.extend(("--cd", str(Path(project).resolve())))
        if spec.model.strip():
            arguments.extend(("--model", spec.model.strip()))
        arguments.append(build_initial_prompt(spec, project))

    command = _windows_command(arguments, environment)
    variables = {
        "CENTRAL_AGENT_SESSION": spec.session_id,
        "CENTRAL_AGENT_NAME": spec.name,
        "CENTRAL_AGENT_ROLE": spec.role,
        "CENTRAL_AGENT_TYPE": spec.tool_id,
        "CENTRAL_AGENT_MASTER": "1" if spec.orchestrator else "0",
        "CENTRAL_AGENT_PROJECT": str(Path(project).resolve()),
    }
    return AgentLaunch(command, variables, spec.tool.label)


def _windows_command(
    arguments: Sequence[str],
    environment: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    executable = Path(arguments[0])
    if executable.suffix.lower() not in {".bat", ".cmd"}:
        return tuple(arguments)

    variables = os.environ if environment is None else environment
    command_processor = variables.get("COMSPEC", r"C:\Windows\System32\cmd.exe")
    return (
        command_processor,
        "/d",
        "/s",
        "/c",
        subprocess.list2cmdline(list(arguments)),
    )
