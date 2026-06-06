from __future__ import annotations

import argparse
import io
import json
import tarfile
from datetime import datetime
from pathlib import Path

import numpy as np


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-root", type=Path, required=True, help="Linkerhand-Open-World-Dataset root directory")
    parser.add_argument("--out", type=Path, default=Path("../artifacts/dataset_scan"))
    parser.add_argument("--sample-limit", type=int, default=3)
    return parser.parse_args()


def _label_from_member(member_name: str) -> str:
    parts = Path(member_name).parts
    if len(parts) <= 2:
        return str(Path(member_name).parent)
    if "session_" in parts[-2]:
        return " / ".join(parts[:-2])
    return " / ".join(parts[:-1])


def _read_json(tf: tarfile.TarFile, member: tarfile.TarInfo) -> dict:
    fp = tf.extractfile(member)
    if fp is None:
        return {}
    with fp:
        return json.loads(fp.read().decode("utf-8"))


def _read_npz_summary(tf: tarfile.TarFile, member: tarfile.TarInfo) -> dict:
    fp = tf.extractfile(member)
    if fp is None:
        return {}
    with fp:
        data = np.load(io.BytesIO(fp.read()))
        summary = {"keys": list(data.files)}
        for key in ("timestamps", "qpos", "qvel", "effort", "actions"):
            if key in data:
                arr = data[key]
                summary[f"{key}_shape"] = list(arr.shape)
                if arr.size:
                    summary[f"{key}_min"] = float(np.nanmin(arr))
                    summary[f"{key}_max"] = float(np.nanmax(arr))
        return summary


def scan_archive(path: Path, sample_limit: int) -> dict:
    result = {
        "archive": str(path),
        "archive_name": path.name,
        "size_bytes": path.stat().st_size,
        "telemetry_count": 0,
        "metadata_count": 0,
        "task_labels": {},
        "metadata_samples": [],
        "telemetry_samples": [],
        "errors": [],
    }
    try:
        with tarfile.open(path, "r:gz") as tf:
            for member in tf:
                if not member.isfile():
                    continue
                if member.name.endswith("/metadata.json"):
                    result["metadata_count"] += 1
                    label = _label_from_member(member.name)
                    result["task_labels"][label] = result["task_labels"].get(label, 0) + 1
                    if len(result["metadata_samples"]) < sample_limit:
                        try:
                            metadata = _read_json(tf, member)
                            result["metadata_samples"].append(
                                {
                                    "member": member.name,
                                    "metadata_keys": sorted(metadata.keys()),
                                    "dt": metadata.get("dt"),
                                    "duration": metadata.get("duration"),
                                    "active_sides": metadata.get("active_sides"),
                                    "left_hand_dof": metadata.get("left_hand_dof"),
                                    "right_hand_dof": metadata.get("right_hand_dof"),
                                    "total_dof": metadata.get("total_dof"),
                                }
                            )
                        except Exception as exc:
                            result["errors"].append(f"{member.name}: metadata read failed: {exc}")
                elif member.name.endswith("/telemetry.npz"):
                    result["telemetry_count"] += 1
                    if len(result["telemetry_samples"]) < sample_limit:
                        try:
                            summary = _read_npz_summary(tf, member)
                            summary["member"] = member.name
                            result["telemetry_samples"].append(summary)
                        except Exception as exc:
                            result["errors"].append(f"{member.name}: telemetry read failed: {exc}")
    except Exception as exc:
        result["errors"].append(f"archive open failed: {exc}")
    return result


def main() -> None:
    args = parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    archives = sorted(args.dataset_root.rglob("*.tar.gz"))
    summaries = [scan_archive(path, args.sample_limit) for path in archives]
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dataset_root": str(args.dataset_root),
        "archive_count": len(archives),
        "archives": summaries,
    }
    out_path = args.out / "archives_summary.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Linkerhand Open-World Dataset Scan", ""]
    for item in summaries:
        lines.append(f"- `{item['archive_name']}`: telemetry={item['telemetry_count']}, metadata={item['metadata_count']}, errors={len(item['errors'])}")
    (args.out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"archives={len(archives)}")
    print(f"saved={out_path}")


if __name__ == "__main__":
    main()
