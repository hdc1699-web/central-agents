"""Data models shared by the user interface and future platform builds."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Profile:
    name: str
    agent: str
    config_dir: str
    default_model: str = ""
    subagent_model: str = ""


@dataclass
class Project:
    id: str
    name: str
    folders: list[str]
