"""Discrete High-Priority 24/7 RTSP Recorder / NVR & Live Stream Service (`127.0.0.1:8770`).

Owns:
- FFmpeg RTSP ring (`ring/`) & 24/7 raw backup (`S:\\ArmoryCam_Raw247`) capture workers (Job-Object supervised)
- Closed-segment motion indexing, bump watchdog, and SQLite key-frame thumbnails (`thumb_store.py`)
- Live MJPEG streams & snapshots (`/api/stream`, `/api/snapshot`, `/api/preview*`, `/api/bump/*`)
- Workout recording session lifecycle (`/api/session/start|pause|resume|stop`)
- 14-day DVR timeline & fMP4 tape streaming (`/api/tapes`, `/api/tape/*`, `/api/bursts`, `/api/backup247/*`)
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ["ARMORY_SERVICE_ROLE"] = "recorder"

try:
    from .armory_cam_server import ArmoryCamService, create_app
    from .service_common import default_cam_root, run_wsgi_service
except ImportError:
    from armory_cam_server import ArmoryCamService, create_app  # type: ignore[no-redef]
    from service_common import default_cam_root, run_wsgi_service  # type: ignore[no-redef]


def main() -> None:
    env_root = os.environ.get("ARMORY_CAM_ROOT", "").strip()
    root_arg = Path(env_root).resolve() if env_root else None
    autostart_env = os.environ.get("ARMORY_VOICE_AUTOSTART", "").strip().lower()
    v_auto = True if not autostart_env else (autostart_env not in ("0", "false", "no"))

    svc = ArmoryCamService(root_dir=root_arg, voice_autostart=v_auto, role="recorder")
    app = create_app(svc)
    run_wsgi_service(
        service_name="recorder",
        app=app,
        root_dir=root_arg or default_cam_root(),
        priority="high",
        low_io=False,
        on_start_after_bind=svc.start_background,
        on_stop=svc.stop_background,
    )


if __name__ == "__main__":
    main()
