"""Testes dos caminhos de configuração independentes de plataforma."""

import tempfile
import unittest
from pathlib import Path

from central_agents.paths import existing_config_file, user_config_dir


class UserConfigDirTests(unittest.TestCase):
    def test_linux_uses_xdg_config_home(self):
        result = user_config_dir(
            home="/home/ana",
            environ={"XDG_CONFIG_HOME": "/dados/config"},
            platform_name="posix",
        )

        self.assertEqual(result, Path("/dados/config/central-agentes"))

    def test_linux_falls_back_to_home_config(self):
        result = user_config_dir(
            home="/home/ana",
            environ={},
            platform_name="posix",
        )

        self.assertEqual(result, Path("/home/ana/.config/central-agentes"))

    def test_windows_uses_appdata(self):
        result = user_config_dir(
            home="C:/Users/Ana",
            environ={"APPDATA": "D:/Perfis/Ana/Roaming"},
            platform_name="nt",
        )

        self.assertEqual(result, Path("D:/Perfis/Ana/Roaming/Central de Agentes"))

    def test_windows_falls_back_to_roaming_inside_home(self):
        result = user_config_dir(
            home="C:/Users/Ana",
            environ={},
            platform_name="nt",
        )

        self.assertEqual(result, Path("C:/Users/Ana/AppData/Roaming/Central de Agentes"))


class ExistingConfigFileTests(unittest.TestCase):
    def test_uses_legacy_file_only_until_current_file_exists(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            current = root / "config" / "estado.json"
            legacy = root / "aplicativo" / "estado.json"
            legacy.parent.mkdir()
            legacy.write_text("{}", encoding="utf-8")

            self.assertEqual(existing_config_file(current, legacy), legacy)

            current.parent.mkdir()
            current.write_text("{}", encoding="utf-8")

            self.assertEqual(existing_config_file(current, legacy), current)


if __name__ == "__main__":
    unittest.main()
