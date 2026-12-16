import json
from pathlib import Path

from app.services.action_importer import import_trajectory_csv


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


def test_import_twice_keeps_unique_ids(tmp_path: Path):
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

    assert first["id"] != second["id"]
    assert len({item["id"] for item in payload["actions"]}) == 2
