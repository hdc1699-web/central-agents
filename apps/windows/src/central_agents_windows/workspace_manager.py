"""Criação segura de áreas Git isoladas para os agentes."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .paths import user_data_dir


@dataclass(frozen=True, slots=True)
class RepositoryInfo:
    git_available: bool
    is_repository: bool
    root: Path | None = None
    has_commits: bool = False
    has_local_changes: bool = False
    error: str = ""


@dataclass(frozen=True, slots=True)
class AgentWorkspace:
    working_directory: Path
    original_project: Path
    isolated: bool
    branch: str = ""

    @classmethod
    def shared(cls, project: str | Path) -> "AgentWorkspace":
        resolved = Path(project).resolve()
        return cls(resolved, resolved, False)


@dataclass(frozen=True, slots=True)
class InitializationResult:
    repository: RepositoryInfo
    created_repository: bool
    files_added: int
    commit_hash: str


class WorktreeError(RuntimeError):
    """Não foi possível preparar uma área Git isolada."""


class WorktreeManager:
    def __init__(
        self,
        base_dir: Path | None = None,
        git_executable: str | None = None,
    ) -> None:
        self.base_dir = base_dir or user_data_dir() / "worktrees"
        self.git_executable = git_executable or _find_git_executable()

    def inspect(self, project: str | Path) -> RepositoryInfo:
        if not self.git_executable:
            return RepositoryInfo(False, False, error="Git não encontrado no Windows")

        selected = Path(project).resolve()
        try:
            root_result = self._run(selected, "rev-parse", "--show-toplevel")
        except WorktreeError as error:
            return RepositoryInfo(True, False, error=str(error))
        if root_result.returncode != 0:
            return RepositoryInfo(True, False, error="A pasta não pertence a um repositório Git")

        root = Path(root_result.stdout.strip()).resolve()
        head = self._run(root, "rev-parse", "--verify", "HEAD")
        try:
            status = self._run(root, "status", "--porcelain")
        except WorktreeError as error:
            return RepositoryInfo(
                True,
                True,
                root=root,
                has_commits=head.returncode == 0,
                error=str(error),
            )
        return RepositoryInfo(
            git_available=True,
            is_repository=True,
            root=root,
            has_commits=head.returncode == 0,
            has_local_changes=bool(status.stdout.strip()),
            error="" if status.returncode == 0 else status.stderr.strip(),
        )

    def initialize(self, project: str | Path) -> InitializationResult:
        if not self.git_executable:
            raise WorktreeError("Git não encontrado no Windows")
        selected = Path(project).resolve()
        if not selected.is_dir():
            raise WorktreeError("A pasta escolhida não existe ou não pode ser acessada.")

        current = self.inspect(selected)
        if current.is_repository and current.has_commits:
            return InitializationResult(current, False, 0, "")

        created_repository = not current.is_repository
        if created_repository:
            initialized = self._run(selected, "init", timeout=30)
            if initialized.returncode != 0:
                detail = initialized.stderr.strip() or initialized.stdout.strip()
                raise WorktreeError(f"Git não conseguiu iniciar o histórico: {detail}")

        repository = self.inspect(selected)
        if not repository.is_repository or repository.root is None:
            raise WorktreeError("O histórico local foi iniciado, mas não pôde ser validado.")
        root = repository.root

        if self._run(root, "config", "--get", "user.name").returncode != 0:
            self._require_success(
                root,
                "config",
                "--local",
                "user.name",
                "Central de Agentes (local)",
            )
        if self._run(root, "config", "--get", "user.email").returncode != 0:
            self._require_success(
                root,
                "config",
                "--local",
                "user.email",
                "central-agents@local.invalid",
            )

        self._require_success(root, "add", "-A", "--", ".", timeout=60)
        staged = self._run(root, "diff", "--cached", "--name-only", "-z")
        files_added = len([item for item in staged.stdout.split("\0") if item])
        self._require_success(
            root,
            "-c",
            "core.hooksPath=NUL",
            "commit",
            "--no-gpg-sign",
            "--allow-empty",
            "-m",
            "chore: criar ponto inicial local",
            timeout=60,
        )
        commit_hash = self._require_success(root, "rev-parse", "--short", "HEAD").stdout.strip()
        verified = self.inspect(root)
        if not verified.has_commits:
            raise WorktreeError("O primeiro checkpoint não pôde ser confirmado.")
        return InitializationResult(
            repository=verified,
            created_repository=created_repository,
            files_added=files_added,
            commit_hash=commit_hash,
        )

    def prepare(
        self,
        project: str | Path,
        session_id: str,
        agent_name: str,
    ) -> AgentWorkspace:
        repository = self.inspect(project)
        if not repository.git_available:
            raise WorktreeError(repository.error)
        if not repository.is_repository or repository.root is None:
            raise WorktreeError("O isolamento exige uma pasta pertencente a um repositório Git.")
        if not repository.has_commits:
            raise WorktreeError("Crie o primeiro checkpoint local antes do worktree.")

        base = self.base_dir.resolve()
        project_key = hashlib.sha256(
            os.path.normcase(str(repository.root)).encode("utf-8")
        ).hexdigest()[:12]
        agent_slug = _safe_slug(agent_name)
        suffix = re.sub(r"[^a-zA-Z0-9]", "", session_id)[:12] or "sessao"
        branch = f"central/windows/{agent_slug}-{suffix}"
        target = (base / project_key / f"{agent_slug}-{suffix}").resolve()
        if not target.is_relative_to(base):
            raise WorktreeError("O caminho calculado para o worktree é inválido.")
        if target.exists():
            raise WorktreeError(f"A área isolada já existe: {target}")

        target.parent.mkdir(parents=True, exist_ok=True)
        created = self._run(
            repository.root,
            "worktree",
            "add",
            "-b",
            branch,
            str(target),
            "HEAD",
            timeout=60,
        )
        if created.returncode != 0:
            detail = created.stderr.strip() or created.stdout.strip()
            raise WorktreeError(f"Git não conseguiu criar o worktree: {detail}")

        return AgentWorkspace(
            working_directory=target,
            original_project=repository.root,
            isolated=True,
            branch=branch,
        )

    def _run(
        self,
        project: Path,
        *arguments: str,
        timeout: int = 10,
    ) -> subprocess.CompletedProcess[str]:
        if not self.git_executable:
            raise WorktreeError("Git não encontrado no Windows")
        try:
            return subprocess.run(
                [self.git_executable, "-C", str(project), *arguments],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise WorktreeError(f"Falha ao executar o Git: {error}") from error

    def _require_success(
        self,
        project: Path,
        *arguments: str,
        timeout: int = 10,
    ) -> subprocess.CompletedProcess[str]:
        result = self._run(project, *arguments, timeout=timeout)
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise WorktreeError(f"Git não conseguiu concluir a operação: {detail}")
        return result


def _safe_slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return (slug or "agente")[:30]


def _find_git_executable() -> str | None:
    """Prefere o futuro Git privado do instalador e aceita o Git do sistema."""

    configured = os.environ.get("CENTRAL_AGENTS_GIT", "").strip()
    candidates = (
        Path(configured) if configured else None,
        Path(sys.executable).resolve().parent / "runtime" / "git" / "cmd" / "git.exe",
        Path(__file__).resolve().parents[2] / "runtime" / "git" / "cmd" / "git.exe",
    )
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return str(candidate)
    return shutil.which("git.exe") or shutil.which("git")
