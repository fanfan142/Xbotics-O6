import numpy as np
import pytest

from app.services.safety import SafetyConfig, SafetyError, check_overshoot, limit_step_sequence, qpos_to_sdk, sdk_to_qpos, to_sdk_trajectory


def test_qpos_to_sdk_invert_maps_open_low_to_sdk_open():
    qpos = np.asarray([[0.0, 0.0, 1.57, 1.57, 0.785, 0.785]], dtype=np.float32)
    sdk = qpos_to_sdk(qpos, qpos_max=1.57, mapping="invert")

    assert sdk[0, 0] == pytest.approx(100.0)
    assert sdk[0, 2] == pytest.approx(0.0)
    assert sdk[0, 4] == pytest.approx(50.0, abs=0.1)


def test_limit_step_sequence_interpolates_large_jumps():
    points = np.asarray([[0, 0, 0, 0, 0, 0], [0.1, 0, 0, 0, 0, 0]], dtype=np.float32)
    limited = limit_step_sequence(points, max_step=0.04)

    assert len(limited) == 4
    assert float(np.max(np.abs(np.diff(limited, axis=0)))) <= 0.04001


def test_to_sdk_rejects_nan():
    with pytest.raises(SafetyError):
        to_sdk_trajectory(np.asarray([[float("nan")] * 6]), "dataset_qpos", SafetyConfig())


def test_sdk_to_qpos_roundtrip_for_invert_mapping():
    qpos = np.asarray([[0.0, 0.1, 1.2, 0.5, 0.2, 1.57]], dtype=np.float32)
    sdk = qpos_to_sdk(qpos)
    recovered = sdk_to_qpos(sdk)

    assert recovered == pytest.approx(qpos, abs=1e-4)


def test_check_overshoot_rejects_large_error():
    config = SafetyConfig(overshoot_tolerance=0.01)
    with pytest.raises(SafetyError):
        check_overshoot(np.asarray([0, 0, 0, 0, 0, 0], dtype=np.float32), [0, 0, 0, 0, 0, 0], "dataset_qpos", config)


def test_validate_trajectory_uses_configured_qpos_max():
    from app.services.safety import validate_trajectory

    arr = np.asarray([[0.0, 0.0, 1.8, 0.0, 0.0, 0.0]], dtype=np.float32)
    assert validate_trajectory(arr, "dataset_qpos", qpos_max=2.0).shape == (1, 6)
    with pytest.raises(SafetyError):
        validate_trajectory(arr, "dataset_qpos")
