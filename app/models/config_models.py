from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class O6Config:
    side: str = "right"
    interface_name: str = "PCAN_USBBUS1"
    interface_type: str = "pcan"
    default_speed: int = 80
    default_acceleration: int = 60
    default_torque: int = 50
    timeout_ms: int = 600
    force_timeout_ms: int = 1200


@dataclass
class UIConfig:
    theme: str = "dark"
    window_title: str = "Xbotics O6 控制台"
    window_width: int = 1440
    window_height: int = 920
    show_angles: bool = True
    show_effort: bool = True
    show_temperature: bool = False
    show_fault: bool = True


@dataclass
class SafetyConfigModel:
    speed_protection_enabled: bool = True
    max_step_per_frame: float = 0.04
    min_frame_dt_s: float = 0.04
    overshoot_protection_enabled: bool = True
    overshoot_tolerance: float = 0.12
    current_protection_enabled: bool = False
    max_effort_or_current: float = 0.0
    stop_on_read_error: bool = False


@dataclass
class ActionLibraryConfig:
    path: str = "runtime/action_library/manifest.json"
    qpos_max: float = 1.57
    qpos_mapping: str = "invert"
    thumb_abd_mode: str = "same"


@dataclass
class AppConfig:
    o6: O6Config = field(default_factory=O6Config)
    ui: UIConfig = field(default_factory=UIConfig)
    safety: SafetyConfigModel = field(default_factory=SafetyConfigModel)
    action_library: ActionLibraryConfig = field(default_factory=ActionLibraryConfig)


def _merge_dataclass(cls, payload: dict | None):
    obj = cls()
    if not isinstance(payload, dict):
        return obj
    valid = set(obj.__dataclass_fields__.keys())
    values = {key: value for key, value in payload.items() if key in valid}
    return cls(**{**asdict(obj), **values})


def app_config_from_dict(payload: dict | None) -> AppConfig:
    payload = payload or {}
    return AppConfig(
        o6=_merge_dataclass(O6Config, payload.get("o6")),
        ui=_merge_dataclass(UIConfig, payload.get("ui")),
        safety=_merge_dataclass(SafetyConfigModel, payload.get("safety")),
        action_library=_merge_dataclass(ActionLibraryConfig, payload.get("action_library")),
    )


def load_app_config(path: Path) -> AppConfig:
    if not path.exists():
        return AppConfig()
    return app_config_from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_app_config(path: Path, config: AppConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
