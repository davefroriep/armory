"""Isolated, low-priority 2021-2026 Legacy Lifting Archive Audit & Vault Service (`127.0.0.1:8773`).

Serves `/legacy-audit` and `/api/legacy/*` at `BelowNormal` CPU + `Low` I/O priority with
`CUDA_VISIBLE_DEVICES=""` (0 MiB VRAM). Coordinates `S:\\ArmoryCam\\clips\\index.jsonl` updates
during `POST /api/legacy/promote` via `file_locks.clips_index_lock`.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = ""
try:
    from .file_locks import set_process_priority as _early_prio
except ImportError:
    from file_locks import set_process_priority as _early_prio  # type: ignore[no-redef]
_early_prio("below_normal", low_io=True)

from flask import Flask

try:
    from .legacy_audit_ui import register_legacy_routes
    from .service_common import default_cam_root, install_common_middleware, run_wsgi_service
except ImportError:
    from legacy_audit_ui import register_legacy_routes  # type: ignore[no-redef]
    from service_common import default_cam_root, install_common_middleware, run_wsgi_service  # type: ignore[no-redef]


def create_legacy_app(root_dir: Path | None = None) -> Flask:
    eff_root = (root_dir or default_cam_root()).resolve()
    app = Flask("armory-legacy")
    app.config["MAX_CONTENT_LENGTH"] = 128 * 1024 * 1024
    install_common_middleware(
        app,
        "legacy",
        extra_health_fn=lambda: {"legacyRoot": str(eff_root / "legacy")},
    )
    register_legacy_routes(
        app,
        legacy_root=eff_root / "legacy",
        clips_root=eff_root / "clips",
    )
    return app


def main() -> None:
    root = default_cam_root()
    app = create_legacy_app(root)
    run_wsgi_service(
        service_name="legacy",
        app=app,
        root_dir=root,
        priority="below_normal",
        low_io=True,
    )


if __name__ == "__main__":
    main()
