"""Testes dos perfis e comandos de agentes no Windows."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from central_agents_windows.agent_profiles import (
    AgentSpec,
    _is_packaged_codex_binary,
    build_agent_launch,
    build_initial_prompt,
    detect_tools,
)


class AgentProfilesTests(unittest.TestCase):
    def test_detects_only_working_tools(self) -> None:
        paths = {
            "codex.cmd": r"C:\ferramentas\codex.cmd",
            "claude.exe": r"C:\ferramentas\claude.exe",
            "powershell.exe": r"C:\Windows\powershell.exe",
        }
        tools = detect_tools(
            which=paths.get,
            probe=lambda path: "claude" not in path,
        )

        self.assertTrue(tools["codex"].available)
        self.assertFalse(tools["claude"].available)
        self.assertFalse(tools["gemini"].available)
        self.assertTrue(tools["powershell"].available)

    def test_refreshes_path_saved_after_application_started(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            bin_directory = Path(folder) / "OpenAI" / "Codex" / "bin"
            bin_directory.mkdir(parents=True)
            executable = bin_directory / "codex.exe"
            executable.touch()
            environment = {
                "PATH": "",
                "LOCALAPPDATA": str(Path(folder) / "outro-local"),
                "APPDATA": str(Path(folder) / "dados"),
                "USERPROFILE": folder,
            }

            with patch(
                "central_agents_windows.agent_profiles._persistent_windows_paths",
                return_value=(str(bin_directory),),
            ):
                tools = detect_tools(
                    environment=environment,
                    probe=lambda _path: True,
                )

            self.assertEqual(tools["codex"].executable, str(executable))

    def test_ignores_private_codex_binary_from_desktop_app(self) -> None:
        packaged = (
            r"C:\Program Files\WindowsApps\OpenAI.Codex_1.0_x64__publisher"
            r"\app\resources\codex.exe"
        )

        self.assertTrue(_is_packaged_codex_binary("codex", packaged))
        self.assertFalse(_is_packaged_codex_binary("claude", packaged))

    def test_builds_codex_command_prompt_and_agent_environment(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            tools = detect_tools(
                which=lambda command: (
                    r"C:\ferramentas\codex.cmd"
                    if command == "codex.cmd"
                    else None
                ),
                probe=lambda _path: True,
            )
            spec = AgentSpec(
                name="Arquiteto",
                role="Arquiteto de Software",
                tool_id="codex",
                mission="Planejar a nova arquitetura.",
                model="modelo-teste",
                orchestrator=True,
            )

            launch = build_agent_launch(
                spec,
                project,
                tools,
                environment={"COMSPEC": r"C:\Windows\cmd.exe"},
            )

            self.assertEqual(launch.command[0], r"C:\Windows\cmd.exe")
            self.assertIn("--cd", launch.command[-1])
            self.assertIn("--model", launch.command[-1])
            self.assertIn("Planejar a nova arquitetura", launch.command[-1])
            self.assertEqual(launch.environment["CENTRAL_AGENT_NAME"], "Arquiteto")
            self.assertEqual(launch.environment["CENTRAL_AGENT_MASTER"], "1")

    def test_prompt_identifies_specialist_and_project(self) -> None:
        spec = AgentSpec(
            name="QA",
            role="Revisor QA / Segurança",
            tool_id="codex",
        )
        prompt = build_initial_prompt(spec, Path.cwd())
        self.assertIn("QA", prompt)
        self.assertIn("Revisor QA / Segurança", prompt)
        self.assertIn("agente especialista", prompt)


if __name__ == "__main__":
    unittest.main()
