"""Tests for the platform-independent data models."""

import unittest
from dataclasses import asdict

from central_agents.models import Profile, Project


class ProfileTests(unittest.TestCase):
    def test_optional_models_default_to_empty_strings(self):
        profile = Profile("Conta principal", "codex", "/tmp/codex")

        self.assertEqual(profile.default_model, "")
        self.assertEqual(profile.subagent_model, "")


class ProjectTests(unittest.TestCase):
    def test_project_can_be_serialized_as_a_dictionary(self):
        project = Project("demo", "Projeto demo", ["/workspace/api"])

        self.assertEqual(
            asdict(project),
            {
                "id": "demo",
                "name": "Projeto demo",
                "folders": ["/workspace/api"],
            },
        )


if __name__ == "__main__":
    unittest.main()
