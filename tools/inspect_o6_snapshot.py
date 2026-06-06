from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.o6_service import O6Service


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path("../artifacts"))
    parser.add_argument("--side", default="right")
    parser.add_argument("--interface-name", default="PCAN_USBBUS1")
    parser.add_argument("--interface-type", default="pcan")
    parser.add_argument("--timeout-ms", type=float, default=500)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    service = O6Service(
        side=args.side,
        interface_name=args.interface_name,
        interface_type=args.interface_type,
    )
    ok = service.connect()
    print(f"connect={ok} error={service.connection_error}")
    state = service.get_device_state(blocking=True, timeout_ms=args.timeout_ms)
    payload = asdict(state)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    service.disconnect()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_path = args.out_dir / f"inspect_o6_snapshot_{stamp}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"saved={out_path}")


if __name__ == "__main__":
    main()
