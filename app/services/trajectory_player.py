from __future__ import annotations

import csv
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from app.models.action_library import JOINT_ORDER, ActionDefinition
from app.services.safety import SafetyConfig, SafetyError, check_current_limit, check_overshoot, to_sdk_trajectory


@dataclass(frozen=True)
class Trajectory:
    time_s: np.ndarray
    points: np.ndarray
    units: str
    joint_order: list[str]


@dataclass(frozen=True)
class PlayResult:
    ok: bool
    message: str
    frames_sent: int = 0


def load_csv_trajectory(path: Path, units: str = "dataset_qpos") -> Trajectory:
    rows: list[list[float]] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [name for name in ["time_s", *JOINT_ORDER] if name not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"轨迹 CSV 缺少列：{missing}")
        for row in reader:
            rows.append([float(row["time_s"]), *[float(row[name]) for name in JOINT_ORDER]])
    if not rows:
        raise ValueError(f"轨迹 CSV 为空：{path}")
    arr = np.asarray(rows, dtype=np.float32)
    return Trajectory(time_s=arr[:, 0], points=arr[:, 1:], units=units, joint_order=list(JOINT_ORDER))


class TrajectoryPlayer:
    def __init__(self, safety_config: SafetyConfig | None = None) -> None:
        self.safety_config = safety_config or SafetyConfig()

    def play(
        self,
        action: ActionDefinition,
        o6_service,
        stop_event: threading.Event | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> PlayResult:
        stop_event = stop_event or threading.Event()
        try:
            trajectory = load_csv_trajectory(action.trajectory, units=action.units)
            sdk_points = to_sdk_trajectory(trajectory.points, trajectory.units, self.safety_config)
        except (OSError, ValueError, SafetyError) as exc:
            return PlayResult(False, f"{action.label_zh} 轨迹无效：{exc}")

        total = len(sdk_points)
        if not getattr(o6_service, "is_connected", False):
            return PlayResult(False, "O6 未连接，无法播放轨迹")

        sent = 0
        started = time.monotonic()
        for idx, target in enumerate(sdk_points):
            if stop_event.is_set():
                return PlayResult(False, f"{action.label_zh} 已停止", sent)

            if idx > 0:
                desired_t = max(
                    float(trajectory.time_s[min(idx, len(trajectory.time_s) - 1)]),
                    idx * self.safety_config.min_frame_dt_s,
                )
                delay = started + desired_t - time.monotonic()
                if delay > 0:
                    time.sleep(delay)

            if self.safety_config.current_protection_enabled and idx % 10 == 0:
                state = o6_service.get_device_state(blocking=False)
                try:
                    check_current_limit(state, self.safety_config)
                except SafetyError as exc:
                    return PlayResult(False, str(exc), sent)

            if not o6_service.set_angles([float(v) for v in target]):
                return PlayResult(False, f"{action.label_zh} 第 {idx + 1}/{total} 帧发送失败", sent)
            sent += 1
            if progress_callback is not None:
                progress_callback(sent, total)

        if self.safety_config.overshoot_protection_enabled:
            try:
                state = o6_service.get_device_state(blocking=True)
                check_overshoot(trajectory.points[-1], state.angles, trajectory.units, self.safety_config)
            except SafetyError as exc:
                return PlayResult(False, str(exc), sent)
            except Exception as exc:
                if self.safety_config.stop_on_read_error:
                    return PlayResult(False, f"过冲检查读取失败：{exc}", sent)

        return PlayResult(True, f"{action.label_zh} 播放完成", sent)
