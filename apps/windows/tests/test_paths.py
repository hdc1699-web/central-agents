from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SOURCE_DIR))

from central_agents_windows.paths import user_data_dir


class UserDataDirTests(unittest.TestCase):
    def test_uses_local_app_data_when_available(self) -> None:
        result = user_data_dir({"LOCALAPPDATA": r"C:\Users\Teste\AppData\Local"})

        self.assertEqual(
            result,
            Path(r"C:\Users\Teste\AppData\Local") / "Central de Agentes",
        )

    def test_falls_back_to_the_windows_home_structure(self) -> None:
        result = user_data_dir({}, home=Path(r"C:\Users\Teste"))

        self.assertEqual(
            result,
            Path(r"C:\Users\Teste\AppData\Local\Central de Agentes"),
        )


if __name__ == "__main__":
    unittest.main()
