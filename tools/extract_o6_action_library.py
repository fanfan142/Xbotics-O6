from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import sys
import tarfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.models.action_library import JOINT_ORDER
from app.services.safety import max_abs_step


WORK_ROOT = PROJECT_ROOT.parent
RIGHT_HAND = slice(20, 26)
NEUTRAL_OPEN_POSE = np.asarray([0.01, 0.0, 0.01, 0.01, 0.01, 0.01], dtype=np.float32)
BEND_CHANNELS = np.asarray([0, 2, 3, 4, 5])


@dataclass
class Candidate:
    archive: str
    archive_path: Path
    task_label: str
    episode: str
    source_telemetry: Path
    dt_s: float
    start_frame: int
    end_frame: int
    closure_gain: float
    start_pose: np.ndarray
    end_pose: np.ndarray
    delta: np.ndarray
    deploy: np.ndarray
    phases: list[str]

    @property
    def key(self) -> tuple[str, str, int, int]:
        return (self.archive, self.episode, self.start_frame, self.end_frame)


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    label_zh: str
    category: str
    patterns: tuple[str, ...]
    score_name: str
    risk: str = "medium"


ACTION_SPECS = [
    ActionSpec("dataset_cylinder_grasp", "圆柱抓取", "物体抓取", ("圆柱",), "object"),
    ActionSpec("dataset_cuboid_grasp", "长方体抓取", "物体抓取", ("长方",), "object"),
    ActionSpec("dataset_hexagonal_prism_grasp", "六边柱抓取", "物体抓取", ("六边",), "object"),
    ActionSpec("dataset_triangular_prism_grasp", "三角柱抓取", "物体抓取", ("三角",), "object"),
    ActionSpec("dataset_l_shape_grasp", "L 型物体抓取", "物体抓取", ("L型", "l型", "L 型"), "object"),
    ActionSpec("dataset_tube_grasp_1", "试管抓取 1", "物体抓取", ("试管抓取1", "试管抓取 1"), "object"),
    ActionSpec("dataset_tube_grasp_2", "试管抓取 2", "物体抓取", ("试管抓取2", "试管抓取 2"), "object"),
    ActionSpec("dataset_front_half_close", "前指半闭合", "手型模式", tuple(), "front_half_close", "low"),
    ActionSpec("dataset_front_pinch", "前指夹持", "手型模式", tuple(), "front_pinch", "low"),
    ActionSpec("dataset_power_envelope", "强包络", "手型模式", tuple(), "power_envelope"),
    ActionSpec("dataset_full_envelope_a", "全指包络 A", "手型模式", tuple(), "full_envelope"),
    ActionSpec("dataset_full_envelope_b", "全指包络 B", "手型模式", tuple(), "full_envelope"),
    ActionSpec("dataset_lateral_envelope", "侧向强包络", "手型模式", tuple(), "lateral_envelope"),
    ActionSpec("dataset_thumb_abduction_synergy", "拇指外展协同", "手型模式", tuple(), "thumb_abduction", "low"),
    ActionSpec("dataset_index_thumb_synergy", "食指-拇指协同", "手型模式", tuple(), "index_thumb", "low"),
    ActionSpec("dataset_thumb_deep_wrap", "拇指深包覆", "手型模式", tuple(), "thumb_deep_wrap"),
    ActionSpec("dataset_l_shape_pinch_tendency", "L 型捏取倾向", "手型模式", ("L型", "l型", "L 型"), "l_shape_pinch", "low"),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-root", type=Path, required=True, help="linkerhand+linkerarm dataset directory")
    parser.add_argument("--artifacts-out", type=Path, default=WORK_ROOT / "artifacts" / "action_extraction")
    parser.add_argument("--runtime-out", type=Path, default=PROJECT_ROOT / "runtime" / "action_library")
    parser.add_argument("--dt", type=float, default=0.04)
    parser.add_argument("--ramp-s", type=float, default=2.0)
    parser.add_argument("--start-hold-s", type=float, default=0.6)
    parser.add_argument("--end-hold-s", type=float, default=1.0)
    parser.add_argument("--max-step", type=float, default=0.04)
    parser.add_argument("--min-motion", type=float, default=0.35)
    parser.add_argument("--min-closure-gain", type=float, default=0.35)
    parser.add_argument("--force-cache", action="store_true")
    parser.add_argument("--max-episodes-per-archive", type=int, default=0)
    return parser.parse_args()


def archive_stem(path: Path) -> str:
    return path.name[:-7] if path.name.endswith(".tar.gz") else path.stem


def extract_cache(archive: Path, cache_root: Path, force: bool) -> Path:
    target = cache_root / archive_stem(archive)
    marker = target / ".extract_done"
    if force and target.exists():
        shutil.rmtree(target)
    if marker.exists():
        return target
    target.mkdir(parents=True, exist_ok=True)
    selected = 0
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf:
            if not member.isfile():
                continue
            if not (member.name.endswith("/telemetry.npz") or member.name.endswith("/metadata.json")):
                continue
            rel_name = Path(member.name)
            if rel_name.is_absolute() or ".." in rel_name.parts:
                continue
            out_path = target / rel_name
            out_path.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(member)
            if src is None:
                continue
            with src, out_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            selected += 1
    marker.write_text(f"source={archive}\nselected_files={selected}\n", encoding="utf-8")
    return target


def load_metadata(ep_dir: Path) -> dict:
    path = ep_dir / "metadata.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def infer_dt(metadata: dict, timestamps: np.ndarray | None, frames: int) -> float:
    if "dt" in metadata:
        try:
            return float(metadata["dt"])
        except Exception:
            pass
    if timestamps is not None and len(timestamps) >= 2:
        diffs = np.diff(timestamps.astype(float))
        diffs = diffs[np.isfinite(diffs)]
        if len(diffs):
            return float(np.median(diffs))
    duration = metadata.get("duration")
    if duration and frames > 1:
        return float(duration) / float(frames - 1)
    return 0.04


def task_label(cache_archive_dir: Path, ep_dir: Path) -> str:
    rel = ep_dir.relative_to(cache_archive_dir)
    parts = rel.parts
    if len(parts) <= 1:
        return str(rel)
    if "session_" in parts[-2]:
        return " / ".join(parts[:-2])
    return " / ".join(parts[:-1])


def smooth(x: np.ndarray, window: int = 9) -> np.ndarray:
    if len(x) < 3:
        return x
    window = min(window, len(x) if len(x) % 2 == 1 else len(x) - 1)
    if window < 3:
        return x
    pad = window // 2
    padded = np.pad(x, (pad, pad), mode="edge")
    return np.convolve(padded, np.ones(window) / window, mode="valid")


def closure_score(hand_qpos: np.ndarray) -> np.ndarray:
    return hand_qpos[:, BEND_CHANNELS].sum(axis=1) + 0.4 * hand_qpos[:, 1]


def best_rising_segment(score: np.ndarray, min_frames: int = 6) -> tuple[int, int, float] | None:
    score = smooth(score)
    min_value = float(score[0])
    min_idx = 0
    best = None
    best_gain = -math.inf
    for idx, value in enumerate(score):
        if value < min_value:
            min_value = float(value)
            min_idx = idx
        gain = float(value - min_value)
        if idx - min_idx >= min_frames and gain > best_gain:
            best_gain = gain
            best = (min_idx, idx, gain)
    return best


def resample_by_dt(qpos: np.ndarray, src_dt: float, dst_dt: float) -> np.ndarray:
    if len(qpos) < 2 or abs(src_dt - dst_dt) < 1e-9:
        return qpos.astype(np.float32)
    duration = src_dt * (len(qpos) - 1)
    src_t = np.linspace(0.0, duration, len(qpos))
    dst_t = np.arange(0.0, duration + 0.5 * dst_dt, dst_dt)
    out = np.zeros((len(dst_t), qpos.shape[1]), dtype=np.float32)
    for i in range(qpos.shape[1]):
        out[:, i] = np.interp(dst_t, src_t, qpos[:, i])
    return out


def make_deploy(raw_segment: np.ndarray, dt: float, ramp_s: float, start_hold_s: float, end_hold_s: float) -> tuple[np.ndarray, list[str]]:
    ramp_frames = max(2, int(round(ramp_s / dt)) + 1)
    start_hold_frames = max(0, int(round(start_hold_s / dt)))
    end_hold_frames = max(0, int(round(end_hold_s / dt)))
    ramp = np.linspace(NEUTRAL_OPEN_POSE, raw_segment[0], ramp_frames, dtype=np.float32)
    start_hold = np.repeat(raw_segment[0:1], start_hold_frames, axis=0)
    end_hold = np.repeat(raw_segment[-1:], end_hold_frames, axis=0)
    deploy = np.vstack([ramp, start_hold, raw_segment, end_hold]).astype(np.float32)
    phases = (
        ["ramp_to_dataset_start"] * len(ramp)
        + ["hold_start"] * len(start_hold)
        + ["closing_segment"] * len(raw_segment)
        + ["hold_closed"] * len(end_hold)
    )
    return deploy, phases


def speed_limit(qpos: np.ndarray, phases: list[str], max_step: float) -> tuple[np.ndarray, list[str]]:
    if len(qpos) < 2:
        return qpos.astype(np.float32), phases
    out = [qpos[0].astype(np.float32)]
    out_phases = [phases[0]]
    for idx in range(1, len(qpos)):
        prev = out[-1]
        curr = qpos[idx]
        steps = max(1, int(math.ceil(float(np.max(np.abs(curr - prev))) / max_step)))
        for step in range(1, steps + 1):
            alpha = step / steps
            out.append((prev + alpha * (curr - prev)).astype(np.float32))
            out_phases.append(phases[idx])
    return np.stack(out), out_phases


def collect_candidates(args: argparse.Namespace) -> list[Candidate]:
    cache_root = args.artifacts_out / "telemetry_cache"
    cache_root.mkdir(parents=True, exist_ok=True)
    candidates: list[Candidate] = []
    for archive in sorted(args.dataset_root.glob("*.tar.gz")):
        cache_dir = extract_cache(archive, cache_root, args.force_cache)
        telemetry_paths = sorted(cache_dir.rglob("telemetry.npz"))
        if args.max_episodes_per_archive:
            telemetry_paths = telemetry_paths[: args.max_episodes_per_archive]
        for telemetry_path in telemetry_paths:
            ep_dir = telemetry_path.parent
            metadata = load_metadata(ep_dir)
            try:
                data = np.load(telemetry_path)
                if "qpos" not in data or data["qpos"].ndim != 2 or data["qpos"].shape[1] < 26:
                    continue
                hand = data["qpos"][:, RIGHT_HAND].astype(np.float32)
                if not np.isfinite(hand).all():
                    continue
                motion = float(np.sum(np.nanmax(hand, axis=0) - np.nanmin(hand, axis=0)))
                if motion < args.min_motion:
                    continue
                segment = best_rising_segment(closure_score(hand))
                if segment is None:
                    continue
                start, end, gain = segment
                if gain < args.min_closure_gain:
                    continue
                timestamps = data["timestamps"].astype(np.float64) if "timestamps" in data else None
                src_dt = infer_dt(metadata, timestamps, len(hand))
                raw = resample_by_dt(hand[start : end + 1], src_dt=src_dt, dst_dt=args.dt)
                deploy, phases = make_deploy(raw, args.dt, args.ramp_s, args.start_hold_s, args.end_hold_s)
                deploy, phases = speed_limit(deploy, phases, args.max_step)
                candidates.append(
                    Candidate(
                        archive=archive_stem(archive),
                        archive_path=archive,
                        task_label=task_label(cache_dir, ep_dir),
                        episode=ep_dir.name,
                        source_telemetry=telemetry_path,
                        dt_s=args.dt,
                        start_frame=start,
                        end_frame=end,
                        closure_gain=gain,
                        start_pose=raw[0],
                        end_pose=raw[-1],
                        delta=raw[-1] - raw[0],
                        deploy=deploy,
                        phases=phases,
                    )
                )
            except Exception:
                continue
    return candidates


def matches(candidate: Candidate, patterns: tuple[str, ...]) -> bool:
    if not patterns:
        return True
    haystack = f"{candidate.task_label} {candidate.archive}".lower()
    return any(pattern.lower() in haystack for pattern in patterns)


def score_candidate(candidate: Candidate, score_name: str) -> float:
    final = candidate.end_pose
    delta = np.maximum(candidate.delta, 0.0)
    bend = final[BEND_CHANNELS]
    mean_bend = float(np.mean(bend))
    min_bend = float(np.min(bend))
    front = float(np.mean(final[[2, 3]]))
    rear = float(np.mean(final[[4, 5]]))
    open_cost = float(np.mean(np.abs(candidate.start_pose - NEUTRAL_OPEN_POSE)))
    if score_name == "object":
        return candidate.closure_gain - 0.7 * open_cost
    if score_name == "front_half_close":
        return front - 0.45 * rear - abs(mean_bend - 0.75)
    if score_name == "front_pinch":
        return float(final[0] + final[2] - 0.35 * np.mean(final[[3, 4, 5]]))
    if score_name == "power_envelope":
        return candidate.closure_gain + mean_bend
    if score_name == "full_envelope":
        return mean_bend + min_bend
    if score_name == "lateral_envelope":
        return mean_bend + float(final[1])
    if score_name == "thumb_abduction":
        return float(delta[1] + final[1])
    if score_name == "index_thumb":
        return float(delta[0] + delta[2] - 0.25 * np.mean(delta[[3, 4, 5]]))
    if score_name == "thumb_deep_wrap":
        return float(final[0] + delta[0])
    if score_name == "l_shape_pinch":
        return float(final[0] + final[2] + candidate.closure_gain)
    return candidate.closure_gain


def choose_actions(candidates: list[Candidate]) -> list[tuple[ActionSpec, Candidate, float]]:
    chosen: list[tuple[ActionSpec, Candidate, float]] = []
    used: set[tuple[str, str, int, int]] = set()
    for spec in ACTION_SPECS:
        pool = [item for item in candidates if matches(item, spec.patterns)]
        pool_unused = [item for item in pool if item.key not in used]
        if pool_unused:
            pool = pool_unused
        if not pool:
            continue
        scored = [(score_candidate(item, spec.score_name), item) for item in pool]
        score, candidate = max(scored, key=lambda item: item[0])
        chosen.append((spec, candidate, score))
        used.add(candidate.key)
    return chosen


def write_trajectory_csv(path: Path, qpos: np.ndarray, dt: float) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["time_s", *JOINT_ORDER])
        for idx, row in enumerate(qpos):
            writer.writerow([f"{idx * dt:.6f}", *[f"{float(v):.8f}" for v in row]])


def write_runtime_library(args: argparse.Namespace, candidates_count: int, selected: list[tuple[ActionSpec, Candidate, float]]) -> None:
    traj_dir = args.runtime_out / "trajectories"
    traj_dir.mkdir(parents=True, exist_ok=True)
    actions = []
    index_rows = []
    for spec, candidate, score in selected:
        trajectory_rel = Path("trajectories") / f"{spec.action_id}.csv"
        trajectory_path = args.runtime_out / trajectory_rel
        write_trajectory_csv(trajectory_path, candidate.deploy, args.dt)
        duration = (len(candidate.deploy) - 1) * args.dt
        actions.append(
            {
                "id": spec.action_id,
                "label_zh": spec.label_zh,
                "category": spec.category,
                "source": str(candidate.archive_path),
                "trajectory": trajectory_rel.as_posix(),
                "frames": int(len(candidate.deploy)),
                "duration_s": round(duration, 6),
                "units": "dataset_qpos",
                "risk": spec.risk,
                "description": f"{candidate.task_label} / {candidate.episode}",
            }
        )
        index_rows.append(
            {
                "action_id": spec.action_id,
                "label_zh": spec.label_zh,
                "category": spec.category,
                "source_archive": candidate.archive,
                "task_label": candidate.task_label,
                "episode": candidate.episode,
                "source_start_frame": candidate.start_frame,
                "source_end_frame": candidate.end_frame,
                "frames": len(candidate.deploy),
                "duration_s": f"{duration:.6f}",
                "max_abs_step": f"{max_abs_step(candidate.deploy):.8f}",
                "score": f"{score:.8f}",
                "trajectory": str(trajectory_path),
            }
        )

    manifest = {
        "version": 1,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "joint_order": JOINT_ORDER,
        "dt_s": args.dt,
        "units_note": "dataset_qpos, runtime maps to Linkerbot SDK 0-100 by invert mapping before set_angles",
        "actions": actions,
    }
    args.runtime_out.mkdir(parents=True, exist_ok=True)
    (args.runtime_out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    args.artifacts_out.mkdir(parents=True, exist_ok=True)
    with (args.artifacts_out / "selected_actions.csv").open("w", newline="", encoding="utf-8") as f:
        fields = list(index_rows[0].keys()) if index_rows else []
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(index_rows)
    report_lines = [
        "# O6 Action Library Extraction Report",
        "",
        f"- generated_at: {manifest['generated_at']}",
        f"- candidate_count: {candidates_count}",
        f"- joint_order: {', '.join(JOINT_ORDER)}",
        f"- dt_s: {args.dt}",
        f"- max_step_limit: {args.max_step}",
        "",
        "## Selected Actions",
        "",
        f"- source_candidates: {candidates_count}",
        f"- selected_actions: {len(selected)}",
        "",
        "| 动作 | 分类 | 来源 | episode | 帧数 | 时长(s) | 最大步长 |",
        "| --- | --- | --- | --- | ---: | ---: | ---: |",
    ]
    for row in index_rows:
        report_lines.append(
            f"| {row['label_zh']} | {row['category']} | {row['task_label']} | {row['episode']} | {row['frames']} | {row['duration_s']} | {row['max_abs_step']} |"
        )
    (args.artifacts_out / "report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")


def write_candidates_index(args: argparse.Namespace, candidates: list[Candidate]) -> None:
    args.artifacts_out.mkdir(parents=True, exist_ok=True)
    rows = []
    for item in candidates:
        rows.append(
            {
                "archive": item.archive,
                "task_label": item.task_label,
                "episode": item.episode,
                "start_frame": item.start_frame,
                "end_frame": item.end_frame,
                "closure_gain": f"{item.closure_gain:.8f}",
                "frames": len(item.deploy),
                "max_abs_step": f"{max_abs_step(item.deploy):.8f}",
                "source_telemetry": str(item.source_telemetry),
            }
        )
    with (args.artifacts_out / "candidate_segments.csv").open("w", newline="", encoding="utf-8") as f:
        fields = list(rows[0].keys()) if rows else ["archive", "task_label", "episode"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    args = parse_args()
    candidates = collect_candidates(args)
    if not candidates:
        raise SystemExit("No O6 right-hand candidates were extracted.")
    selected = choose_actions(candidates)
    if not selected:
        raise SystemExit("No actions selected.")
    write_candidates_index(args, candidates)
    write_runtime_library(args, len(candidates), selected)
    print(f"candidates={len(candidates)}")
    print(f"selected={len(selected)}")
    print(f"manifest={args.runtime_out / 'manifest.json'}")
    print(f"report={args.artifacts_out / 'report.md'}")


if __name__ == "__main__":
    main()
