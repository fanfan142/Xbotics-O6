import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.models.action_library import ActionDefinition
from app.services.safety import SafetyConfig
from app.services.trajectory_player import TrajectoryPlayer


class FakeO6Service:
    is_connected = True

    def __init__(self):
        self.commands = []
        self.state_queries = 0

    def set_angles(self, angles):
        self.commands.append(list(angles))
        return True

    def get_device_state(self, blocking=False):
        self.state_queries += 1
        angles = list(self.commands[-1]) if self.commands else None
        return SimpleNamespace(angles=angles, current=None, effort=None, torque=None)


def test_player_sends_csv_frames(tmp_path: Path):
    csv_path = tmp_path / "traj.csv"
    csv_path.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0,0,0,0,0,0\n"
        "0.04,0.02,0,0,0,0,0\n",
        encoding="utf-8",
    )
    action = ActionDefinition("a", "动作", "测试", "dataset", csv_path, 2, 0.04, "dataset_qpos")
    service = FakeO6Service()
    player = TrajectoryPlayer(SafetyConfig(min_frame_dt_s=0))

    result = player.play(action, service)

    assert result.ok
    assert result.frames_sent == 2
    assert len(service.commands) == 2
    # dataset_qpos uses invert mapping: 0 -> 100, 0.02 -> 100 * (1 - 0.02 / 1.57).
    assert service.commands[0] == pytest.approx([100.0] * 6, abs=0.01)
    assert service.commands[1][0] == pytest.approx(100.0 * (1.0 - 0.02 / 1.57), abs=0.05)
    assert service.commands[1][1:] == pytest.approx([100.0] * 5, abs=0.01)
    # Overshoot protection reads the device state after playback.
    assert service.state_queries == 1


def test_player_stop_event_interrupts(tmp_path: Path):
    csv_path = tmp_path / "traj.csv"
    csv_path.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0,0,0,0,0,0\n",
        encoding="utf-8",
    )
    action = ActionDefinition("a", "动作", "测试", "dataset", csv_path, 1, 0, "dataset_qpos")
    service = FakeO6Service()
    stop = threading.Event()
    stop.set()

    result = TrajectoryPlayer(SafetyConfig(min_frame_dt_s=0)).play(action, service, stop_event=stop)

    assert not result.ok
    assert result.frames_sent == 0
    assert service.commands == []


class _FixedStateO6Service(FakeO6Service):
    def __init__(self, angles=None, current=None, effort=None, torque=None):
        super().__init__()
        self._angles = angles
        self._current = current
        self._effort = effort
        self._torque = torque

    def get_device_state(self, blocking=False):
        self.state_queries += 1
        return SimpleNamespace(angles=self._angles, current=self._current, effort=self._effort, torque=self._torque)


def test_player_stop_event_interrupts_during_frame_wait(tmp_path: Path):
    csv_path = tmp_path / "traj.csv"
    csv_path.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0,0,0,0,0,0\n"
        "0.50,0,0,0,0,0,0\n",
        encoding="utf-8",
    )
    action = ActionDefinition("a", "动作", "测试", "dataset", csv_path, 2, 0.5, "dataset_qpos")
    service = FakeO6Service()
    stop = threading.Event()
    player = TrajectoryPlayer(SafetyConfig(min_frame_dt_s=0.5))
    box = {}
    worker = threading.Thread(target=lambda: box.setdefault("result", player.play(action, service, stop_event=stop)))
    worker.start()
    try:
        deadline = time.monotonic() + 1.0
        while len(service.commands) < 1 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert len(service.commands) == 1
        stop.set()
        worker.join(timeout=1.0)
    finally:
        stop.set()
        worker.join(timeout=1.0)

    assert not worker.is_alive()
    result = box["result"]
    assert not result.ok
    assert result.frames_sent == 1
    assert len(service.commands) == 1


def test_player_fails_when_overshoot_detected(tmp_path: Path):
    csv_path = tmp_path / "traj.csv"
    csv_path.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0.02,0,0,0,0,0\n",
        encoding="utf-8",
    )
    action = ActionDefinition("a", "动作", "测试", "dataset", csv_path, 1, 0.0, "dataset_qpos")
    service = _FixedStateO6Service(angles=[0.0] * 6)
    result = TrajectoryPlayer(SafetyConfig(min_frame_dt_s=0)).play(action, service)

    assert not result.ok
    assert result.frames_sent == 1
    assert "偏差过大" in result.message
    assert service.state_queries == 1


def test_player_current_protection_blocks_before_send(tmp_path: Path):
    csv_path = tmp_path / "traj.csv"
    csv_path.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0,0,0,0,0,0\n",
        encoding="utf-8",
    )
    action = ActionDefinition("a", "动作", "测试", "dataset", csv_path, 1, 0.0, "dataset_qpos")
    service = _FixedStateO6Service(angles=[100.0] * 6, current=[50.0] * 6)
    config = SafetyConfig(min_frame_dt_s=0, current_protection_enabled=True, max_effort_or_current=10.0)
    result = TrajectoryPlayer(config).play(action, service)

    assert not result.ok
    assert result.frames_sent == 0
    assert service.commands == []
    assert "电流/力矩超过阈值" in result.message
    assert service.state_queries == 1


def test_player_rejects_nan_time_column(tmp_path: Path):
    csv_path = tmp_path / "traj.csv"
    csv_path.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "nan,0,0,0,0,0,0\n",
        encoding="utf-8",
    )
    action = ActionDefinition("a", "动作", "测试", "dataset", csv_path, 1, 0.0, "dataset_qpos")
    service = FakeO6Service()
    result = TrajectoryPlayer(SafetyConfig(min_frame_dt_s=0)).play(action, service)

    assert not result.ok
    assert result.frames_sent == 0
    assert "轨迹无效" in result.message
    assert service.commands == []
