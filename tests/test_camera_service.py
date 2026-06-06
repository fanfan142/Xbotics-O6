from pathlib import Path

import app.services.camera_service as camera_service_module


def test_model_path_copies_asset_to_ascii_safe_cache(tmp_path: Path, monkeypatch):
    asset = tmp_path / "project assets" / "hand_landmarker.task"
    asset.parent.mkdir()
    asset.write_bytes(b"model")

    monkeypatch.setattr(camera_service_module, "MODEL_PATH", asset)
    monkeypatch.setattr(camera_service_module.Path, "home", lambda: tmp_path / "home")

    resolved = camera_service_module._model_path()

    assert resolved == tmp_path / "home" / ".cache" / "mediapipe" / "hand_landmarker.task"
    assert resolved.read_bytes() == b"model"
