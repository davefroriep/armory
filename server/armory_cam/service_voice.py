"""Discrete High-Priority Voice, OWW (`Hey Jarvis`), Room Audio & ArmoryClicker Service (`127.0.0.1:8768`).

Owns:
- Anker PowerConf S330 WASAPI microphone + Realtek Line-In Dual-Stage AEC
- `Hey Jarvis` openWakeWord + Dual-Brain ASR (`faster-whisper` CUDA + `Parakeet TDT v2` CPU for Clicker + `Cohere 2 Nano` CPU for `Hey Jarvis` / room rescue + `Kim_Vocal_2` ONNX CUDA)
- `RoomAudioRecorder` 75s RAM ring + 14-day `audio_tapes/`
- ArmoryClicker HTTP PTT/telemetry/OTA + `EspNowBridge` USB serial receiver
- Phone Voice & Two-Way Workout Remote SSE bus (`/api/voice/*`, `/api/remote/cmd`, `/api/remote/ack`)
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ["ARMORY_SERVICE_ROLE"] = "voice"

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

    svc = ArmoryCamService(root_dir=root_arg, voice_autostart=v_auto, role="voice")
    app = create_app(svc)
    run_wsgi_service(
        service_name="voice",
        app=app,
        root_dir=root_arg or default_cam_root(),
        priority="high",
        low_io=False,
        on_start_after_bind=svc.start_background,
        on_stop=svc.stop_background,
    )


if __name__ == "__main__":
    main()
