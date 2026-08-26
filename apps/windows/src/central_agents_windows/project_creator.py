"""Criação segura de projetos locais para a edição Windows."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


_INVALID_WINDOWS_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


@dataclass(frozen=True, slots=True)
class CreatedProject:
    """Resultado da criação de uma nova pasta de projeto."""

    path: Path
    readme_created: bool


class ProjectCreationError(RuntimeError):
    """A pasta do projeto não pôde ser criada com segurança."""


class ProjectCreator:
    """Cria uma pasta nova sem substituir conteúdo existente."""

    def create(
        self,
        base_directory: str | Path,
        name: str,
        *,
        create_readme: bool = True,
    ) -> CreatedProject:
        base = Path(base_directory).expanduser()
        safe_name = safe_project_name(name)

        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ProjectCreationError(
                f"Não foi possível preparar a pasta de projetos: {error}"
            ) from error
        if not base.is_dir():
            raise ProjectCreationError("O local escolhido não é uma pasta válida.")

        project = self._reserve_available_directory(base, safe_name)
        readme_created = False
        if create_readme:
            try:
                (project / "README.md").write_text(
                    _initial_readme(project.name),
                    encoding="utf-8",
                )
                readme_created = True
            except OSError as error:
                try:
                    project.rmdir()
                except OSError:
                    pass
                raise ProjectCreationError(
                    f"A pasta foi preparada, mas o arquivo inicial não pôde ser criado: {error}"
                ) from error

        return CreatedProject(project.resolve(), readme_created)

    @staticmethod
    def _reserve_available_directory(base: Path, name: str) -> Path:
        for suffix in range(1, 10_000):
            candidate_name = name if suffix == 1 else f"{name} {suffix}"
            candidate = base / candidate_name
            try:
                candidate.mkdir()
            except FileExistsError:
                continue
            except OSError as error:
                raise ProjectCreationError(
                    f"Não foi possível criar a pasta do projeto: {error}"
                ) from error
            return candidate
        raise ProjectCreationError("Não foi possível encontrar um nome de pasta disponível.")


def safe_project_name(value: str) -> str:
    """Converte um título em um nome de pasta aceito pelo Windows."""

    name = _INVALID_WINDOWS_CHARACTERS.sub(" ", value)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        raise ProjectCreationError("Informe um nome para o projeto.")
    name = name[:80].rstrip(" .")
    if name.upper() in _RESERVED_WINDOWS_NAMES:
        name = f"{name} projeto"
    return name


def _initial_readme(project_name: str) -> str:
    return (
        f"# {project_name}\n\n"
        "Este projeto foi criado localmente pela Central de Agentes.\n\n"
        "Adicione aqui os arquivos, objetivos e instruções que os agentes deverão "
        "usar. Nada é enviado para a internet ou para o GitHub automaticamente.\n"
    )
