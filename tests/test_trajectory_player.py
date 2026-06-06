import threading
from pathlib import Path

from app.models.action_library import ActionDefinition
from app.services.safety import SafetyConfig
from app.services.trajectory_player import TrajectoryPlayer


class FakeO6Service:
    is_connected = True

    def __init__(self):
        self.commands = []

    def set_angles(self, angles):
        self.commands.append(list(angles))
        return True

    def get_device_state(self, blocking=False):
        return object()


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
