"""Discrete Clips, YOLO11n-Pose Rep Vision, Lift Linker, Analytics & Share Compiler Service (`127.0.0.1:8769`).

Owns:
- Live & post-set clip cutting (`/api/clip*`, `/api/clips*`, `/clips/*`, `/previews/*`)
- Shared CUDA `yolo11n-pose.pt` (`lift_detector.py`, `bar_tracker.py`, `pose_calibration.py`)
- Verified-Lifts Linker & Finish Reconcile (`/api/sets/*`, `/api/session/reconcile`, `/api/gemini/usage`)
- Per-clip Rep Kinematics sidecars (`clip_analytics.py`, `suggest_rep_windows`)
- Nightly Clip Audit review UI & Backfill Manager (`/clip-audit*`, `/api/clips/audits*`, `/api/clips/backfill/*`)
- Highlights & Rep Peek `900x1124` NVENC reel compiler (`/api/shares*` -> `S:\\ArmoryCam\\shares`)
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ["ARMORY_SERVICE_ROLE"] = "clips"

try:
    from .armory_cam_server import ArmoryCamService, create_app
    from .service_common import default_cam_root, run_wsgi_service
except ImportError:
    from armory_cam_server import ArmoryCamService, create_app  # type: ignore[no-redef]
    from service_common import default_cam_root, run_wsgi_service  # type: ignore[no-redef]


def main() -> None:
    env_root = os.environ.get("ARMORY_CAM_ROOT", "").strip()
    root_arg = Path(env_root).resolve() if env_root else None

    svc = ArmoryCamService(root_dir=root_arg, voice_autostart=False, role="clips")
    app = create_app(svc)
    run_wsgi_service(
        service_name="clips",
        app=app,
        root_dir=root_arg or default_cam_root(),
        priority="above_normal",
        low_io=False,
        on_start_after_bind=svc.start_background,
        on_stop=svc.stop_background,
    )


if __name__ == "__main__":
    main()
