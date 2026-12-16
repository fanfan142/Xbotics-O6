import numpy as np
import pytest

from app.services.safety import (
    SafetyConfig,
    SafetyError,
    check_current_limit,
    check_overshoot,
    limit_step_sequence,
    qpos_to_sdk,
    sdk_to_qpos,
    to_sdk_trajectory,
    validate_trajectory,
)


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
    arr = np.asarray([[0.0, 0.0, 1.8, 0.0, 0.0, 0.0]], dtype=np.float32)
    assert validate_trajectory(arr, "dataset_qpos", qpos_max=2.0).shape == (1, 6)
    with pytest.raises(SafetyError):
        validate_trajectory(arr, "dataset_qpos")


def test_thumb_abd_hold_open_matches_mapping_direction():
    qpos = np.asarray([[0.5, 0.5, 0.0, 0.0, 0.0, 0.0]], dtype=np.float32)
    direct_sdk = qpos_to_sdk(qpos, mapping="direct", thumb_abd_mode="hold-open")
    assert float(direct_sdk[0, 1]) == pytest.approx(100.0)
    direct_back = sdk_to_qpos(direct_sdk, mapping="direct", thumb_abd_mode="hold-open")
    assert float(direct_back[0, 1]) == pytest.approx(1.57)

    invert_sdk = qpos_to_sdk(qpos, mapping="invert", thumb_abd_mode="hold-open")
    assert float(invert_sdk[0, 1]) == pytest.approx(100.0)
    invert_back = sdk_to_qpos(invert_sdk, mapping="invert", thumb_abd_mode="hold-open")
    assert float(invert_back[0, 1]) == pytest.approx(0.0)


def test_qpos_to_sdk_accepts_one_dimensional_input():
    sdk = qpos_to_sdk(np.zeros(6, dtype=np.float32))
    assert sdk.shape == (1, 6)
    assert sdk[0] == pytest.approx([100.0] * 6)


def test_validate_and_limit_reject_nonpositive_or_nonfinite_parameters():
    arr = np.zeros((1, 6), dtype=np.float32)
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(SafetyError):
            validate_trajectory(arr, "dataset_qpos", qpos_max=bad)
        with pytest.raises(SafetyError):
            limit_step_sequence(np.zeros((2, 6), dtype=np.float32), max_step=bad)
        with pytest.raises(SafetyError):
            qpos_to_sdk(arr, qpos_max=bad)
        with pytest.raises(SafetyError):
            sdk_to_qpos(arr, qpos_max=bad)


def _state(current=None, effort=None, torque=None):
    from types import SimpleNamespace

    return SimpleNamespace(current=current, effort=effort, torque=torque)


def test_check_current_limit_handles_missing_empty_and_nonfinite_values():
    config = SafetyConfig(current_protection_enabled=True, max_effort_or_current=100.0)
    # No readable current/effort/torque: tolerated by default, fatal in strict mode.
    check_current_limit(_state(), config)
    check_current_limit(_state(current=[], effort=[], torque=[]), config)
    strict = SafetyConfig(current_protection_enabled=True, max_effort_or_current=100.0, stop_on_read_error=True)
    with pytest.raises(SafetyError):
        check_current_limit(_state(current=[], effort=None, torque=None), strict)
    # Falls through to effort/torque when earlier fields are empty and trips on limit.
    with pytest.raises(SafetyError):
        check_current_limit(_state(current=[], effort=None, torque=[150.0] * 6), config)
    with pytest.raises(SafetyError):
        check_current_limit(_state(current=[float("nan")] * 6), config)


def test_check_overshoot_handles_unreadable_and_invalid_observations():
    config = SafetyConfig(overshoot_tolerance=0.12)
    target = np.zeros(6, dtype=np.float32)
    assert check_overshoot(target, None, "dataset_qpos", config) is None
    strict = SafetyConfig(overshoot_tolerance=0.12, stop_on_read_error=True)
    with pytest.raises(SafetyError):
        check_overshoot(target, None, "dataset_qpos", strict)
    with pytest.raises(SafetyError):
        check_overshoot(target, [100.0] * 5, "dataset_qpos", config)
    with pytest.raises(SafetyError):
        check_overshoot(target, [float("nan")] * 6, "dataset_qpos", config)
    # SDK 100 == qpos 0 under invert mapping, so the exact observed pose passes.
    assert check_overshoot(target, [100.0] * 6, "dataset_qpos", config) == pytest.approx(0.0, abs=1e-5)
