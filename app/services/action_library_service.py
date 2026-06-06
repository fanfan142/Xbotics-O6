from __future__ import annotations

import json
from collections import OrderedDict
from pathlib import Path

from app.models.action_library import ActionDefinition, ActionLibraryManifest, JOINT_ORDER


class ActionLibraryError(ValueError):
    pass


class ActionLibraryService:
    def __init__(self, manifest_path: Path) -> None:
        self.manifest_path = manifest_path
        self._manifest: ActionLibraryManifest | None = None

    def load_manifest(self) -> ActionLibraryManifest:
        if not self.manifest_path.exists():
            raise FileNotFoundError(f"动作库 manifest 不存在：{self.manifest_path}")
        payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        joint_order = list(payload.get("joint_order", []))
        if joint_order != JOINT_ORDER:
            raise ActionLibraryError(f"动作库关节顺序不匹配：{joint_order}")
        base_dir = self.manifest_path.parent
        actions = []
        seen = set()
        for raw in payload.get("actions", []):
            action_id = str(raw["id"])
            if action_id in seen:
                raise ActionLibraryError(f"动作 ID 重复：{action_id}")
            seen.add(action_id)
            rel_path = Path(raw["trajectory"])
            trajectory = rel_path if rel_path.is_absolute() else base_dir / rel_path
            actions.append(
                ActionDefinition(
                    id=action_id,
                    label_zh=str(raw["label_zh"]),
                    category=str(raw["category"]),
                    source=str(raw.get("source", "")),
                    trajectory=trajectory,
                    frames=int(raw.get("frames", 0)),
                    duration_s=float(raw.get("duration_s", 0.0)),
                    units=str(raw.get("units", "dataset_qpos")),
                    risk=str(raw.get("risk", "medium")),
                    description=str(raw.get("description", "")),
                )
            )
        self._manifest = ActionLibraryManifest(
            version=int(payload.get("version", 1)),
            joint_order=joint_order,
            dt_s=float(payload.get("dt_s", 0.04)),
            actions=actions,
        )
        return self._manifest

    def load(self) -> list[ActionDefinition]:
        return list(self.load_manifest().actions)

    def actions(self) -> list[ActionDefinition]:
        if self._manifest is None:
            return self.load()
        return list(self._manifest.actions)

    def by_category(self) -> dict[str, list[ActionDefinition]]:
        grouped: OrderedDict[str, list[ActionDefinition]] = OrderedDict()
        for action in self.actions():
            grouped.setdefault(action.category, []).append(action)
        return dict(grouped)

    def get(self, action_id: str) -> ActionDefinition | None:
        for action in self.actions():
            if action.id == action_id:
                return action
        return None

    def validate_files(self) -> None:
        missing = [action.trajectory for action in self.actions() if not action.trajectory.exists()]
        if missing:
            joined = "\n".join(str(path) for path in missing)
            raise FileNotFoundError(f"动作轨迹文件缺失：\n{joined}")
