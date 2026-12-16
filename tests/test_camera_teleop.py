import time
from types import SimpleNamespace

from app.services.camera_service import HandDetection
from app.services.camera_teleop import CameraTeleop, map_by_calibration


class SlowFakeO6:
    def __init__(self, delay_s: float = 0.15) -> None:
        self.delay_s = delay_s
        self.commands: list[list[float]] = []

    def set_angles(self, angles, *, protected=True):
        time.sleep(self.delay_s)
        self.commands.append(list(angles))
        return True


def _landmarks():
    points = []
    for idx in range(21):
        points.append(
            SimpleNamespace(
                x=0.2 + (idx % 5) * 0.03,
                y=0.2 + (idx // 5) * 0.04,
                z=0.0,
            )
        )
    return points


def test_process_detection_does_not_block_on_can_send(tmp_path):
    fake_o6 = SlowFakeO6()
    teleop = CameraTeleop(
        camera_service=None,
        o6_service=fake_o6,
        calib_file=tmp_path / "calibration.json",
        max_command_hz=25.0,
    )
    detection = HandDetection(landmarks=_landmarks(), handedness="Right", gesture=None)

    teleop.start()
    try:
        start = time.monotonic()
        angles = teleop.process_detection(detection)
        elapsed = time.monotonic() - start

        assert angles is not None
        assert elapsed < fake_o6.delay_s / 2

        deadline = time.monotonic() + 1.0
        while not fake_o6.commands and time.monotonic() < deadline:
            time.sleep(0.01)
        assert fake_o6.commands
    finally:
        teleop.stop()


def test_map_by_calibration_degenerate_returns_mid_scale():
    assert map_by_calibration(2.0, 1.0, 1.0) == 50


def test_calibration_only_marks_calibrated_modes_on_reload(tmp_path):
    calib_file = tmp_path / "calibration.json"
    teleop = CameraTeleop(camera_service=None, o6_service=object(), calib_file=calib_file)

    teleop.start_calibration("open")
    teleop._calib_samples = [{"angles": [80.0] * 5, "thumb_s": 80.0} for _ in range(30)]
    teleop._finalize_calibration()

    assert teleop.calibration_ready is False
    assert "open" in teleop._calibrated_modes

    reloaded = CameraTeleop(camera_service=None, o6_service=object(), calib_file=calib_file)
    assert reloaded._calibrated_modes == {"open"}
    assert reloaded.calibration_ready is False
