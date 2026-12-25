"""Isolated, low-priority Photo Vault UI & Workout-Guarded Syncthing Watcher (`127.0.0.1:8774`).

Runs `/photo-search` and `/api/photo-vault/*` in its own `BelowNormal` CPU + `Low` I/O process
with `CUDA_VISIBLE_DEVICES=""` (0 MiB GTX 1650 VRAM, CPU SigLIP text tower only) and
`ARMORY_VAULT_NO_INCREMENTAL_AI=1` so background Syncthing photo ingestion never loads CUDA
models or stalls the real-time `Hey Jarvis` OWW / Dual-Brain ASR / Auto-Clip processes.
"""

from __future__ import annotations

import os
from pathlib import Path

# Enforce strictly zero GPU VRAM and BelowNormal + Low I/O priority BEFORE any heavy imports!
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ.setdefault("ARMORY_VAULT_NO_INCREMENTAL_AI", "1")
try:
    from .file_locks import set_process_priority as _early_prio
except ImportError:
    from file_locks import set_process_priority as _early_prio  # type: ignore[no-redef]
_early_prio("below_normal", low_io=True)

from flask import Flask

try:
    from .photo_vault_ui import register_photo_vault_routes
    from .service_common import default_cam_root, install_common_middleware, run_wsgi_service
except ImportError:
    from photo_vault_ui import register_photo_vault_routes  # type: ignore[no-redef]
    from service_common import default_cam_root, install_common_middleware, run_wsgi_service  # type: ignore[no-redef]


def create_photo_vault_app(archive_root: Path | None = None, *, prewarm: bool | None = None) -> Flask:
    app = Flask("armory-photo-vault")
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    eff_prewarm = (os.environ.get("ARMORY_PHOTO_PREWARM", "1") != "0") if prewarm is None else bool(prewarm)
    eager_siglip = os.environ.get("ARMORY_PHOTO_PREWARM_SIGLIP", "0") == "1"
    install_common_middleware(
        app,
        "photo_vault",
        extra_health_fn=lambda: {"gpuDisabled": True, "prewarm": eff_prewarm, "lazySiglip": not eager_siglip},
    )
    if archive_root is not None:
        register_photo_vault_routes(app, archive_root=archive_root, prewarm=eff_prewarm)
    else:
        register_photo_vault_routes(app, prewarm=eff_prewarm)
    return app


def main() -> None:
    root = default_cam_root()
    arch_env = os.environ.get("ARMORY_PHOTO_ARCHIVE_ROOT", "").strip()
    arch = Path(arch_env).resolve() if arch_env else None
    app = create_photo_vault_app(archive_root=arch)
    run_wsgi_service(
        service_name="photo_vault",
        app=app,
        root_dir=root,
        priority="below_normal",
        low_io=True,
    )


if __name__ == "__main__":
    main()
