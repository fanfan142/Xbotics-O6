import json
from pathlib import Path

import pytest

from app.services.action_library_service import ActionLibraryService


def test_load_manifest_groups_and_resolves_paths(tmp_path: Path):
    traj_dir = tmp_path / "trajectories"
    traj_dir.mkdir()
    traj = traj_dir / "a.csv"
    traj.write_text("time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n0,0,0,0,0,0,0\n", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "joint_order": ["thumb_bend", "thumb_abduction", "index_bend", "middle_bend", "ring_bend", "little_bend"],
                "dt_s": 0.04,
                "actions": [
                    {
                        "id": "dataset_a",
                        "label_zh": "动作A",
                        "category": "物体抓取",
                        "source": "dataset",
                        "trajectory": "trajectories/a.csv",
                        "frames": 1,
                        "duration_s": 0,
                        "units": "dataset_qpos",
                        "risk": "medium",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    service = ActionLibraryService(manifest)
    actions = service.load()

    assert actions[0].trajectory == traj
    assert service.by_category()["物体抓取"][0].id == "dataset_a"
    assert service.get("dataset_a") is not None
    service.validate_files()


def test_validate_files_reports_missing(tmp_path: Path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "joint_order": ["thumb_bend", "thumb_abduction", "index_bend", "middle_bend", "ring_bend", "little_bend"],
                "dt_s": 0.04,
                "actions": [
                    {
                        "id": "missing",
                        "label_zh": "缺失",
                        "category": "测试",
                        "source": "dataset",
                        "trajectory": "missing.csv",
                        "frames": 1,
                        "duration_s": 0,
                        "units": "dataset_qpos",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    service = ActionLibraryService(manifest)
    service.load()
    with pytest.raises(FileNotFoundError):
        service.validate_files()
