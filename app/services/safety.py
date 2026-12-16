from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


JOINT_COUNT = 6
QPOS_MAX_DEFAULT = 1.57


@dataclass
class SafetyConfig:
    speed_protection_enabled: bool = True
    max_step_per_frame: float = 0.04
    min_frame_dt_s: float = 0.04
    overshoot_protection_enabled: bool = True
    overshoot_tolerance: float = 0.12
    current_protection_enabled: bool = False
    max_effort_or_current: float = 0.0
    stop_on_read_error: bool = False
    qpos_max: float = QPOS_MAX_DEFAULT
    qpos_mapping: str = "invert"
    thumb_abd_mode: str = "same"


class SafetyError(ValueError):
    pass


def validate_trajectory(points: np.ndarray, units: str, qpos_max: float = QPOS_MAX_DEFAULT) -> np.ndarray:
    arr = np.asarray(points, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[1] != JOINT_COUNT:
        raise SafetyError(f"轨迹必须是 N x 6，当前 shape={arr.shape}")
    if len(arr) == 0:
        raise SafetyError("轨迹为空")
    if not np.isfinite(arr).all():
        raise SafetyError("轨迹包含 NaN 或 inf")
    if units == "dataset_qpos":
        upper = float(qpos_max) + 1e-4
        if upper <= 0:
            raise SafetyError("qpos_max 必须为正数")
        if float(np.min(arr)) < -1e-6 or float(np.max(arr)) > upper:
            raise SafetyError(f"dataset_qpos 超出预期范围 [0, {float(qpos_max):.4f}]：min={float(np.min(arr)):.4f}, max={float(np.max(arr)):.4f}")
    elif units in {"preset_percent", "sdk_percent"}:
        if float(np.min(arr)) < -1e-6 or float(np.max(arr)) > 100.0001:
            raise SafetyError(f"SDK 百分比角度超出 [0, 100]：min={float(np.min(arr)):.4f}, max={float(np.max(arr)):.4f}")
    else:
        raise SafetyError(f"未知轨迹单位：{units}")
    return arr


def max_abs_step(points: np.ndarray) -> float:
    if len(points) < 2:
        return 0.0
    return float(np.max(np.abs(np.diff(points, axis=0))))


def limit_step_sequence(points: np.ndarray, max_step: float) -> np.ndarray:
    if max_step <= 0:
        raise SafetyError("最大每帧步长必须为正数")
    arr = np.asarray(points, dtype=np.float32)
    if len(arr) < 2:
        return arr
    out = [arr[0]]
    for idx in range(1, len(arr)):
        prev = out[-1]
        curr = arr[idx]
        delta = curr - prev
        steps = max(1, int(math.ceil(float(np.max(np.abs(delta))) / max_step)))
        for step in range(1, steps + 1):
            alpha = step / steps
            out.append((prev + alpha * delta).astype(np.float32))
    return np.stack(out).astype(np.float32)


def qpos_to_sdk(qpos: np.ndarray, qpos_max: float = QPOS_MAX_DEFAULT, mapping: str = "invert", thumb_abd_mode: str = "same") -> np.ndarray:
    if qpos_max <= 0:
        raise SafetyError("qpos_max 必须为正数")
    norm = np.clip(np.asarray(qpos, dtype=np.float32) / float(qpos_max), 0.0, 1.0)
    if mapping == "invert":
        sdk = (1.0 - norm) * 100.0
    elif mapping == "direct":
        sdk = norm * 100.0
    else:
        raise SafetyError(f"未知 qpos 映射：{mapping}")

    if thumb_abd_mode != "same":
        if thumb_abd_mode == "invert":
            sdk[:, 1] = (1.0 - norm[:, 1]) * 100.0
        elif thumb_abd_mode == "direct":
            sdk[:, 1] = norm[:, 1] * 100.0
        elif thumb_abd_mode == "hold-open":
            sdk[:, 1] = 100.0
        else:
            raise SafetyError(f"未知拇指外展映射：{thumb_abd_mode}")
    return np.clip(sdk, 0.0, 100.0).astype(np.float32)


def sdk_to_qpos(sdk_angles: np.ndarray, qpos_max: float = QPOS_MAX_DEFAULT, mapping: str = "invert", thumb_abd_mode: str = "same") -> np.ndarray:
    if qpos_max <= 0:
        raise SafetyError("qpos_max 必须为正数")
    sdk = np.clip(np.asarray(sdk_angles, dtype=np.float32), 0.0, 100.0)
    if sdk.ndim == 1:
        sdk = sdk.reshape(1, -1)
    norm = sdk / 100.0
    if mapping == "invert":
        qpos = (1.0 - norm) * float(qpos_max)
    elif mapping == "direct":
        qpos = norm * float(qpos_max)
    else:
        raise SafetyError(f"未知 qpos 映射：{mapping}")

    if thumb_abd_mode != "same":
        if thumb_abd_mode == "invert":
            qpos[:, 1] = (1.0 - norm[:, 1]) * float(qpos_max)
        elif thumb_abd_mode == "direct":
            qpos[:, 1] = norm[:, 1] * float(qpos_max)
        elif thumb_abd_mode == "hold-open":
            qpos[:, 1] = 0.0
        else:
            raise SafetyError(f"未知拇指外展映射：{thumb_abd_mode}")
    return np.clip(qpos, 0.0, float(qpos_max)).astype(np.float32)


def to_sdk_trajectory(points: np.ndarray, units: str, config: SafetyConfig) -> np.ndarray:
    arr = validate_trajectory(points, units, qpos_max=config.qpos_max)
    if units == "dataset_qpos":
        if config.speed_protection_enabled and max_abs_step(arr) > config.max_step_per_frame + 1e-6:
            arr = limit_step_sequence(arr, config.max_step_per_frame)
        sdk = qpos_to_sdk(arr, config.qpos_max, config.qpos_mapping, config.thumb_abd_mode)
    else:
        sdk = arr
    validate_trajectory(sdk, "sdk_percent")
    return sdk


def check_current_limit(state, config: SafetyConfig) -> None:
    if not config.current_protection_enabled or config.max_effort_or_current <= 0:
        return
    values = state.current or state.effort or state.torque
    if values is None:
        if config.stop_on_read_error:
            raise SafetyError("电流/力矩保护已开启，但当前 SDK 未返回可读数据")
        return
    peak = max(abs(float(v)) for v in values)
    if peak > config.max_effort_or_current:
        raise SafetyError(f"电流/力矩超过阈值：{peak:.2f} > {config.max_effort_or_current:.2f}")


def check_overshoot(target: np.ndarray, observed_sdk_angles: list[float] | None, units: str, config: SafetyConfig) -> float | None:
    if not config.overshoot_protection_enabled:
        return None
    if observed_sdk_angles is None:
        if config.stop_on_read_error:
            raise SafetyError("过冲保护已开启，但未读到当前角度")
        return None
    observed = np.asarray(observed_sdk_angles, dtype=np.float32)
    if observed.shape != (JOINT_COUNT,):
        raise SafetyError(f"当前角度数量不是 6：shape={observed.shape}")
    target_arr = np.asarray(target, dtype=np.float32)
    if units == "dataset_qpos":
        observed_arr = sdk_to_qpos(
            observed,
            qpos_max=config.qpos_max,
            mapping=config.qpos_mapping,
            thumb_abd_mode=config.thumb_abd_mode,
        )[0]
    else:
        observed_arr = observed
    error = float(np.max(np.abs(observed_arr - target_arr)))
    if error > config.overshoot_tolerance:
        raise SafetyError(f"执行后姿态偏差过大：{error:.4f} > {config.overshoot_tolerance:.4f}")
    return error
