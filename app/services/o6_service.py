from __future__ import annotations

import sys
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

try:
    from linkerbot import O6
except ImportError:
    _VENDOR_DIR = Path(__file__).resolve().parents[2] / "prompt_version" / "vendor"
    if _VENDOR_DIR.exists() and str(_VENDOR_DIR) not in sys.path:
        sys.path.insert(0, str(_VENDOR_DIR))
    from linkerbot import O6

# ── Preset poses (angles in 0-100 range) ──────────────────────
# [thumb_flex, thumb_abd, index, middle, ring, pinky]
PRESET_POSES: dict[str, list[float]] = {
    "open_hand": [100, 100, 100, 100, 100, 100],
    "half_open": [78, 78, 78, 78, 78, 78],
    "close_hand": [12, 42, 12, 12, 12, 12],
    "rps_paper": [100, 100, 100, 100, 100, 100],
    "rps_rock": [15, 40, 15, 15, 15, 15],
    "rps_scissors": [35, 65, 100, 100, 15, 15],
    "thumbs_up": [100, 80, 12, 12, 12, 12],
    "victory": [35, 65, 100, 100, 15, 15],
    "point_index": [40, 70, 100, 15, 15, 15],
    "ok_sign": [45, 25, 25, 100, 100, 100],
    "love_you": [100, 100, 100, 15, 15, 100],
    "number_three": [36, 34, 100, 100, 100, 0],
    "count_one": [40, 70, 100, 15, 15, 15],
    "count_two": [35, 65, 100, 100, 15, 15],
    "count_five": [100, 100, 100, 100, 100, 100],
    "pinch_light": [25, 35, 25, 100, 100, 100],
    "pinch_medium": [20, 30, 18, 100, 100, 100],
    "power_grip": [25, 45, 20, 25, 30, 35],
}

JOINT_NAMES: list[str] = [
    "拇指弯曲", "拇指侧摆", "食指", "中指", "无名指", "小指",
]

PRESET_ACTIONS: list[tuple[str, str, bool]] = [
    ("张开", "open_hand", False),
    ("半开", "half_open", False),
    ("轻捏", "pinch_light", False),
    ("点赞", "thumbs_up", False),
    ("剪刀", "victory", False),
    ("指向", "point_index", False),
    ("OK", "ok_sign", False),
    ("我爱你", "love_you", False),
    ("数字三", "number_three", False),
    ("数字一", "count_one", False),
    ("数字二", "count_two", False),
    ("数字五", "count_five", False),
    ("握拳", "close_hand", True),
    ("中捏", "pinch_medium", True),
    ("强力抓", "power_grip", True),
]


@dataclass
class O6DeviceState:
    connected: bool
    side: str
    interface_name: str
    interface_type: str
    angles: list[float] | None = None
    effort: list[float] | None = None
    current: list[float] | None = None
    torque: list[float] | None = None
    temperature: list[float] | None = None
    fault: str | None = None
    error: str | None = None


def _to_float_list(value) -> list[float] | None:
    if value is None:
        return None
    for attr in ("angles", "torques", "temperatures", "speeds", "accelerations"):
        nested = getattr(value, attr, None)
        if nested is not None:
            return _to_float_list(nested)
    if hasattr(value, "to_milliamps"):
        try:
            return [float(v) for v in value.to_milliamps()]
        except Exception:
            pass
    if hasattr(value, "to_list"):
        try:
            return [float(v) for v in value.to_list()]
        except Exception:
            pass
    if isinstance(value, (list, tuple)):
        return [float(v) for v in value]
    return None


def _fault_to_text(value) -> str | None:
    if value is None:
        return None
    faults = getattr(value, "faults", value)
    try:
        if hasattr(faults, "has_any_fault") and not faults.has_any_fault():
            return "无故障"
        if hasattr(faults, "to_list"):
            names = []
            for item in faults.to_list():
                # 正常关节的 FaultCode.NONE.get_fault_names() 会返回 ["No faults"]，
                # 只汇总真正有故障的关节，避免出现 “No faults、Overcurrent”。
                if hasattr(item, "has_fault") and not item.has_fault():
                    continue
                if hasattr(item, "get_fault_names"):
                    names.extend(str(name) for name in item.get_fault_names())
            return "、".join(sorted(set(names))) if names else "无故障"
    except Exception:
        return str(value)
    return str(value)


def _call_if_available(obj, method_name: str) -> None:
    method = getattr(obj, method_name, None)
    if callable(method):
        method()


class O6Service:
    """O6 hand CAN control service.

    Holds ONE persistent O6 instance to avoid CAN bus conflicts.
    """

    def __init__(
        self,
        side: Literal["left", "right"] = "right",
        interface_name: str = "PCAN_USBBUS1",
        interface_type: str = "pcan",
        default_speed: float = 80.0,
        default_acceleration: float = 60.0,
        default_torque: float = 50.0,
        speed_protection_enabled: bool = True,
        max_sdk_step_per_command: float = 12.0,
        command_interval_s: float = 0.04,
    ) -> None:
        self._side = side
        self._interface_name = interface_name
        self._interface_type = interface_type
        self._default_speed = float(default_speed)
        self._default_acceleration = float(default_acceleration)
        self._default_torque = float(default_torque)
        self._hand: Optional[O6] = None
        self._lock = threading.Lock()
        self._connected = False
        self._error: Optional[str] = None
        self._speed_protection_enabled = speed_protection_enabled
        self._max_sdk_step_per_command = max_sdk_step_per_command
        self._command_interval_s = command_interval_s
        self._last_commanded_angles: list[float] | None = None
        self._motion_defaults_applied = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def connection_error(self) -> Optional[str]:
        return self._error

    @property
    def side(self) -> str:
        return self._side

    @property
    def interface_name(self) -> str:
        return self._interface_name

    @property
    def interface_type(self) -> str:
        return self._interface_type

    def connect(self) -> bool:
        if self._hand is not None:
            self._connected = True
            return True
        hand = None
        try:
            hand = O6(
                side=self._side,
                interface_name=self._interface_name,
                interface_type=self._interface_type,
            )
            self._stop_polling(hand)
            self._ensure_motion_defaults(hand)
            self._hand = hand
            self._connected = True
            self._error = None
            return True
        except Exception as e:
            self._release_hand(hand)
            self._hand = None
            self._connected = False
            self._motion_defaults_applied = False
            self._error = str(e)
            return False

    def disconnect(self) -> None:
        with self._lock:
            hand = self._hand
            if hand is not None:
                self._release_hand(hand)
                self._hand = None
            self._connected = False
            self._motion_defaults_applied = False
            self._last_commanded_angles = None

    @staticmethod
    def _release_hand(hand) -> None:
        if hand is None:
            return
        try:
            O6Service._stop_polling(hand)
        except Exception:
            pass
        try:
            hand.close()
        except Exception:
            pass

    def _drop_connection_locked(self, exc: Exception) -> None:
        hand = self._hand
        self._hand = None
        self._connected = False
        self._motion_defaults_applied = False
        self._last_commanded_angles = None
        self._error = str(exc)
        self._release_hand(hand)

    def set_angles(self, angles: list[float], *, protected: bool = True) -> bool:
        with self._lock:
            if not self._connected or self._hand is None:
                return False
            try:
                # 目标序列计算（含速度保护的当前角度读取）必须与发送一样持有 _lock，
                # 否则可能与另一线程的发送/读取/断开并发访问同一个 SDK 句柄。
                targets = self._protected_targets(angles) if protected else [self._validate_target(angles)]
                self._ensure_motion_defaults(self._hand)
                for item in targets:
                    self._hand.angle.set_angles(item)
                    self._last_commanded_angles = list(item)
                    if len(targets) > 1:
                        time.sleep(self._command_interval_s)
            except Exception as exc:
                # 在同一个锁区里清理，避免释放锁后另一线程已重连、这里误关新句柄
                self._drop_connection_locked(exc)
                return False
            self._error = None
            return True

    def execute_preset(self, preset_key: str) -> bool:
        angles = PRESET_POSES.get(preset_key)
        if angles is None:
            return False
        # 预设/猜拳/宏预设同样必须经过速度保护插值，避免单帧大跳变。
        return self.set_angles(angles, protected=True)

    def get_angles(self) -> Optional[list[float]]:
        if not self._connected or self._hand is None:
            return None
        with self._lock:
            if not self._connected or self._hand is None:
                return None
            try:
                angles = self._read_angles(self._hand)
            except Exception as exc:
                self._drop_connection_locked(exc)
                return None
            self._error = None
            return angles

    def get_device_state(self, blocking: bool = False, timeout_ms: float = 100) -> O6DeviceState:
        state = O6DeviceState(
            connected=self._connected and self._hand is not None,
            side=self._side,
            interface_name=self._interface_name,
            interface_type=self._interface_type,
            error=self._error,
        )
        if not state.connected or self._hand is None:
            return state

        try:
            with self._lock:
                hand = self._hand
                state.angles = self._read_angles(hand, blocking=blocking, timeout_ms=timeout_ms)
                torque_data = self._read_manager_data(hand, "torque", "get_current_torques", "get_torques_blocking", blocking, timeout_ms)
                torque = _to_float_list(torque_data)
                state.torque = torque
                state.current = torque
                state.effort = torque
                temp_data = self._read_manager_data(hand, "temperature", "get_current_temperatures", "get_temperatures_blocking", blocking, timeout_ms)
                state.temperature = _to_float_list(temp_data)
                fault_data = self._read_manager_data(hand, "fault", "get_current_faults", "get_faults_blocking", blocking, timeout_ms)
                state.fault = _fault_to_text(fault_data)
        except Exception as exc:
            state.error = str(exc)
        return state

    def get_joint_names(self) -> list[str]:
        return list(JOINT_NAMES)

    def _protected_targets(self, angles: list[float]) -> list[list[float]]:
        target = self._validate_target(angles)
        if not self._speed_protection_enabled or self._max_sdk_step_per_command <= 0:
            return [target]
        start = self._last_commanded_angles
        if start is None and self._hand is not None:
            try:
                # 首次下发前缓存为空，必须阻塞读取一次实际角度作为插值起点；
                # 否则第一次大幅跳变会绕过速度保护直接单条下发。
                start = self._read_angles(self._hand, blocking=True)
            except Exception:
                start = None
        if start is None or len(start) != 6:
            return [target]
        max_delta = max(abs(target[i] - float(start[i])) for i in range(6))
        steps = max(1, int(math.ceil(max_delta / self._max_sdk_step_per_command)))
        if steps <= 1:
            return [target]
        out: list[list[float]] = []
        for idx in range(1, steps + 1):
            alpha = idx / steps
            out.append([float(start[i]) + alpha * (target[i] - float(start[i])) for i in range(6)])
        return out

    @staticmethod
    def _validate_target(angles: list[float]) -> list[float]:
        target = [float(v) for v in angles]
        if len(target) != 6:
            raise ValueError(f"Expected 6 angles, got {len(target)}")
        if any(not math.isfinite(v) or v < 0.0 or v > 100.0 for v in target):
            raise ValueError(f"SDK angle out of range [0, 100]: {target}")
        return target

    def _ensure_motion_defaults(self, hand) -> None:
        if self._motion_defaults_applied:
            return
        self._set_manager_values(hand, "torque", "set_torques", self._default_torque)
        self._set_manager_values(hand, "acceleration", "set_accelerations", self._default_acceleration)
        self._set_manager_values(hand, "speed", "set_speeds", self._default_speed)
        self._motion_defaults_applied = True

    @staticmethod
    def _set_manager_values(hand, manager_name: str, method_name: str, value: float) -> None:
        if value <= 0:
            return
        manager = getattr(hand, manager_name, None)
        method = getattr(manager, method_name, None) if manager is not None else None
        if callable(method):
            method([float(value)] * 6)

    @staticmethod
    def _stop_polling(hand) -> None:
        # Old tested SDK exposes stop_polling(); vendored SDK exposes per-manager stop_streaming().
        _call_if_available(hand, "stop_polling")
        for name in ("angle", "force_sensor", "torque", "temperature", "fault"):
            manager = getattr(hand, name, None)
            if manager is not None:
                _call_if_available(manager, "stop_streaming")

    @staticmethod
    def _read_manager_data(hand, manager_name: str, current_method: str, blocking_method: str, blocking: bool, timeout_ms: float):
        manager = getattr(hand, manager_name, None)
        if manager is None:
            return None
        if blocking:
            blocked = getattr(manager, blocking_method, None)
            if callable(blocked):
                try:
                    return blocked(timeout_ms=timeout_ms)
                except Exception:
                    pass
        current = getattr(manager, current_method, None)
        if callable(current):
            data = current()
            if data is not None:
                return data
        return None

    @classmethod
    def _read_angles(cls, hand, blocking: bool = True, timeout_ms: float = 100) -> list[float] | None:
        angle_manager = getattr(hand, "angle", None)
        if angle_manager is None:
            return None

        blocked = getattr(angle_manager, "get_angles_blocking", None)
        if blocking and callable(blocked):
            try:
                values = _to_float_list(blocked(timeout_ms=timeout_ms))
                if values is not None:
                    return values
            except Exception:
                pass

        legacy_blocked = getattr(angle_manager, "get_blocking", None)
        if blocking and callable(legacy_blocked):
            try:
                values = _to_float_list(legacy_blocked(timeout_ms=timeout_ms))
                if values is not None:
                    return values
            except Exception:
                pass

        current = getattr(angle_manager, "get_current_angles", None)
        if callable(current):
            data = current()
            values = _to_float_list(data)
            if values is not None:
                return values

        snapshot = getattr(hand, "get_snapshot", None)
        if callable(snapshot):
            snap = snapshot()
            angle = getattr(snap, "angle", None)
            values = _to_float_list(angle)
            if values is not None:
                return values

        return None
