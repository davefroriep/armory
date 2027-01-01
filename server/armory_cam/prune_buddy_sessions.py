"""Standalone TTL pruner for expired RackClip Buddy sessions (`sessions/buddy-*`).

Safe to run via Windows Task Scheduler (`ArmoryRackClipBuddyCleanup`, daily 03:30) or manually:
  python server/armory_cam/prune_buddy_sessions.py [--root S:\\ArmoryCam\\rackclip_sessions] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from buddy_api import DEFAULT_TTL_SEC, prune_expired_sessions
from storage_adapter import DEFAULT_RACKCLIP_SESSIONS_ROOT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prune expired RackClip Buddy sessions under rackclip_sessions.")
    parser.add_argument(
        "--root",
        default=str(DEFAULT_RACKCLIP_SESSIONS_ROOT),
        help="RackClip sessions root directory (default: S:\\ArmoryCam\\rackclip_sessions)",
    )
    parser.add_argument(
        "--ttl-sec",
        type=int,
        default=DEFAULT_TTL_SEC,
        help="Fallback TTL seconds when session.json is missing/corrupt",
    )
    parser.add_argument("--dry-run", action="store_true", help="Report expired sessions without deleting")
    args = parser.parse_args(argv)

    res = prune_expired_sessions(args.root, default_ttl_sec=args.ttl_sec, dry_run=args.dry_run)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
