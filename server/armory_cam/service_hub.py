"""Discrete Gym Room Hub Service (`127.0.0.1:8772`).

Owns:
- Wallboard TV Relay & Fire TV ADB/WoL auto-wake/sleep (`/wallboard*`, `/api/wallboard/*`)
- Single-mutex Denon AVR (`.15`) & Fire TV Cube (`.151:8767`) House Audio (`/denon`, `/api/audio/*`, `/api/room/*`)
- YouTube Music controller (`/api/music/*`), Gym Displays (`/api/displays/*`), Walk-In Show Studio (`/stage`, `/api/shows/*`)
- Two-Way Workout Remote UI (`/remote`, `/api/remote/state`, `/api/remote/launch`), Calendar (`/calendar`), Spin/Cardio Nodes (`/spin`, `/api/cardio/*`)
- Mission Control `/` dashboard, `/api/config*`, and aggregated `/api/status` & `/api/ping`
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ["ARMORY_SERVICE_ROLE"] = "hub"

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

    svc = ArmoryCamService(root_dir=root_arg, voice_autostart=v_auto, role="hub")
    app = create_app(svc)
    run_wsgi_service(
        service_name="hub",
        app=app,
        root_dir=root_arg or default_cam_root(),
        priority="above_normal",
        low_io=False,
        on_start_after_bind=svc.start_background,
        on_stop=svc.stop_background,
    )


if __name__ == "__main__":
    main()
