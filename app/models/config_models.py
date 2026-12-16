from __future__ import annotations

import json
import math
import os
import tempfile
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


def _coerce_value(default, value):
    """按默认值类型收窄手工编辑/旧版本配置，类型不符或非有限数时回退默认值。"""
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return default
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        if not math.isfinite(number):
            return default
        return int(number)
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return default
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        return number if math.isfinite(number) else default
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return value


def _merge_dataclass(cls, payload: dict | None):
    obj = cls()
    if not isinstance(payload, dict):
        return obj
    defaults = {key: getattr(obj, key) for key in obj.__dataclass_fields__}
    values = {
        key: _coerce_value(defaults[key], value)
        for key, value in payload.items()
        if key in defaults
    }
    return cls(**{**defaults, **values})


def app_config_from_dict(payload: dict | None) -> AppConfig:
    if not isinstance(payload, dict):
        payload = {}
    return AppConfig(
        o6=_merge_dataclass(O6Config, payload.get("o6")),
        ui=_merge_dataclass(UIConfig, payload.get("ui")),
        safety=_merge_dataclass(SafetyConfigModel, payload.get("safety")),
        action_library=_merge_dataclass(ActionLibraryConfig, payload.get("action_library")),
    )


def load_app_config(path: Path) -> AppConfig:
    if not path.exists():
        return AppConfig()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # 配置损坏或不可读时回退默认值，避免手工编辑出错导致主程序无法启动
        return AppConfig()
    return app_config_from_dict(payload)


def save_app_config(path: Path, config: AppConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(config), ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
