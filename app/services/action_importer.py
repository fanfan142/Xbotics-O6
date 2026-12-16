from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from app.models.action_library import JOINT_ORDER
from app.services.safety import QPOS_MAX_DEFAULT, validate_trajectory
from app.services.trajectory_player import load_csv_trajectory


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", text.strip()).strip("_").lower()
    return slug or "trajectory"


def import_trajectory_csv(
    source_csv: Path,
    manifest_path: Path,
    label_zh: str,
    category: str = "导入轨迹",
    units: str = "dataset_qpos",
    qpos_max: float = QPOS_MAX_DEFAULT,
) -> dict:
    trajectory = load_csv_trajectory(source_csv, units=units)
    if trajectory.joint_order != JOINT_ORDER:
        raise ValueError(f"关节顺序不匹配：{trajectory.joint_order}")
    validate_trajectory(trajectory.points, units, qpos_max=qpos_max)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError(f"动作库 manifest 格式无效：{manifest_path}")
    actions = manifest.setdefault("actions", [])
    if not isinstance(actions, list):
        raise ValueError("动作库 manifest 的 actions 字段必须是列表")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_id = f"imported_{timestamp}_{_slugify(source_csv.stem)}"
    existing_ids = {str(item.get("id")) for item in actions if isinstance(item, dict)}
    action_id = base_id
    suffix = 2
    while action_id in existing_ids:
        action_id = f"{base_id}_{suffix}"
        suffix += 1
    target_dir = manifest_path.parent / "trajectories" / "imported"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{action_id}.csv"
    shutil.copy2(source_csv, target_path)

    duration_s = float(trajectory.time_s[-1]) if len(trajectory.time_s) else 0.0
    action = {
        "id": action_id,
        "label_zh": label_zh.strip() or source_csv.stem,
        "category": category,
        "source": str(source_csv),
        "trajectory": target_path.relative_to(manifest_path.parent).as_posix(),
        "frames": int(len(trajectory.points)),
        "duration_s": round(duration_s, 6),
        "units": units,
        "risk": "medium",
        "description": f"用户导入：{source_csv}",
    }
    actions.append(action)
    manifest["generated_at"] = datetime.now().isoformat(timespec="seconds")
    _atomic_write_text(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return action


def _atomic_write_text(path: Path, text: str) -> None:
    """先写临时文件再 os.replace，避免写入中断留下半截 manifest。"""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
