import json
from datetime import datetime as real_datetime
from pathlib import Path

import pytest

import app.services.action_importer as action_importer_module
from app.services.action_importer import import_trajectory_csv

CSV_HEADER = "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"


def test_import_trajectory_csv_appends_manifest(tmp_path: Path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "joint_order": ["thumb_bend", "thumb_abduction", "index_bend", "middle_bend", "ring_bend", "little_bend"],
                "dt_s": 0.04,
                "actions": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    source = tmp_path / "source.csv"
    source.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0,0,0,0,0,0\n"
        "0.04,0.01,0,0,0,0,0\n",
        encoding="utf-8",
    )

    action = import_trajectory_csv(source, manifest, "导入测试")
    payload = json.loads(manifest.read_text(encoding="utf-8"))

    assert action["label_zh"] == "导入测试"
    assert len(payload["actions"]) == 1
    assert (tmp_path / payload["actions"][0]["trajectory"]).exists()
    # The manifest is written atomically and leaves no temp files behind.
    assert list(tmp_path.rglob("*.tmp")) == []


def test_import_twice_keeps_unique_ids(tmp_path: Path, monkeypatch):
    class FrozenDatetime:
        @classmethod
        def now(cls):
            return real_datetime(2026, 1, 2, 3, 4, 5)

    # Freeze the clock so both imports hit the same timestamp and exercise dedup.
    monkeypatch.setattr(action_importer_module, "datetime", FrozenDatetime)

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "joint_order": ["thumb_bend", "thumb_abduction", "index_bend", "middle_bend", "ring_bend", "little_bend"],
                "dt_s": 0.04,
                "actions": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    source = tmp_path / "source.csv"
    source.write_text(
        "time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend\n"
        "0.00,0,0,0,0,0,0\n",
        encoding="utf-8",
    )

    first = import_trajectory_csv(source, manifest, "第一次")
    second = import_trajectory_csv(source, manifest, "第二次")
    payload = json.loads(manifest.read_text(encoding="utf-8"))

    assert first["id"] == "imported_20260102_030405_source"
    assert second["id"] == "imported_20260102_030405_source_2"
    assert len({item["id"] for item in payload["actions"]}) == 2
    for item in payload["actions"]:
        assert (tmp_path / item["trajectory"]).exists()


def _write_source(path: Path, second_row: str | None = None) -> Path:
    rows = CSV_HEADER + "0.00,0,0,0,0,0,0\n"
    if second_row is not None:
        rows += second_row
    path.write_text(rows, encoding="utf-8")
    return path


def test_import_rejects_malformed_manifest_and_out_of_range_values(tmp_path: Path):
    source = _write_source(tmp_path / "source.csv")
    manifest = tmp_path / "manifest.json"

    manifest.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        import_trajectory_csv(source, manifest, "坏清单")
    assert manifest.read_text(encoding="utf-8") == "[]"

    manifest.write_text(json.dumps({"actions": {}}), encoding="utf-8")
    with pytest.raises(ValueError):
        import_trajectory_csv(source, manifest, "坏清单")
    assert json.loads(manifest.read_text(encoding="utf-8")) == {"actions": {}}

    manifest.write_text(json.dumps({"actions": []}), encoding="utf-8")
    bad_source = _write_source(tmp_path / "bad.csv", "0.04,2.0,0,0,0,0,0\n")
    with pytest.raises(ValueError):
        import_trajectory_csv(bad_source, manifest, "越界")
    assert json.loads(manifest.read_text(encoding="utf-8"))["actions"] == []

    assert not (tmp_path / "trajectories").exists()
    assert list(tmp_path.rglob("*.tmp")) == []
