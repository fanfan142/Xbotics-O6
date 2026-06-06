from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


JOINT_ORDER = [
    "thumb_bend",
    "thumb_abduction",
    "index_bend",
    "middle_bend",
    "ring_bend",
    "little_bend",
]


@dataclass(frozen=True)
class ActionDefinition:
    id: str
    label_zh: str
    category: str
    source: str
    trajectory: Path
    frames: int
    duration_s: float
    units: str
    risk: str = "medium"
    description: str = ""


@dataclass(frozen=True)
class ActionLibraryManifest:
    version: int
    joint_order: list[str]
    dt_s: float
    actions: list[ActionDefinition]
