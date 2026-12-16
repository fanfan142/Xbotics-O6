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
    if not np.isfinite(arr[:, 0]).all():
        raise ValueError(f"轨迹 CSV 时间列包含 NaN 或 inf：{path}")
    if len(arr) > 1 and np.any(np.diff(arr[:, 0]) < 0):
        raise ValueError(f"轨迹 CSV 时间列必须单调不减：{path}")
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
        last_sent_at: float | None = None
        min_frame_dt = max(0.0, float(self.safety_config.min_frame_dt_s))
        for idx, target in enumerate(sdk_points):
            if stop_event.is_set():
                return PlayResult(False, f"{action.label_zh} 已停止", sent)

            if idx > 0:
                desired_t = max(
                    float(trajectory.time_s[min(idx, len(trajectory.time_s) - 1)]),
                    idx * min_frame_dt,
                )
                earliest = started + desired_t
                if last_sent_at is not None:
                    # 慢帧后不能“追赶式”连发：以实际发送完成时间保证真实最小帧间隔
                    earliest = max(earliest, last_sent_at + min_frame_dt)
                delay = earliest - time.monotonic()
                if delay > 0:
                    # 用 Event.wait 代替 sleep，保证“停止”请求在长帧间隔期间也能立即生效
                    if stop_event.wait(delay):
                        return PlayResult(False, f"{action.label_zh} 已停止", sent)

            if self.safety_config.current_protection_enabled and (idx % 10 == 0 or idx == total - 1):
                # 电流/力矩保护必须读取实时数据；vendored SDK 的非阻塞接口只返回旧缓存
                state = o6_service.get_device_state(blocking=True)
                try:
                    check_current_limit(state, self.safety_config)
                except SafetyError as exc:
                    return PlayResult(False, str(exc), sent)

            if not o6_service.set_angles([float(v) for v in target]):
                return PlayResult(False, f"{action.label_zh} 第 {idx + 1}/{total} 帧发送失败", sent)
            sent += 1
            last_sent_at = time.monotonic()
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
