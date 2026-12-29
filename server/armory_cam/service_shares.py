"""Isolated, low-priority, read-only Public Shares server (`127.0.0.1:8775`).

Serves `/shares/<slug>/` and `/shares/<path:relpath>` strictly jailed to `S:\\ArmoryCam\\shares`
for Tailscale Funnel (`https://optiplex.tail985e99.ts.net:8443/shares`).
Runs at `BelowNormal` priority with `CUDA_VISIBLE_DEVICES=""` (0 MiB VRAM) and zero access
to cameras, microphone, Denon, ADB, or private APIs.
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

from flask import Flask, Response

try:
    from .service_common import (
        default_cam_root,
        install_common_middleware,
        run_wsgi_service,
        serve_range_file,
    )
except ImportError:
    from service_common import (  # type: ignore[no-redef]
        default_cam_root,
        install_common_middleware,
        run_wsgi_service,
        serve_range_file,
    )


_SHARE_MIME = {
    ".html": "text/html; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}

_SHARE_VIDEO_MIME = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
}

_IMMUTABLE_ASSET_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".css", ".js"}
_IMMUTABLE_CACHE_CONTROL = "public, max-age=86400, immutable"


def create_shares_app(root_dir: Path | None = None) -> Flask:
    eff_root = (root_dir or default_cam_root()).resolve()
    shares_root = eff_root / "shares"
    shares_root.mkdir(parents=True, exist_ok=True)

    app = Flask("armory-shares")
    install_common_middleware(
        app,
        "shares",
        allow_methods="GET, HEAD, OPTIONS",
        extra_health_fn=lambda: {"sharesRoot": str(shares_root)},
    )

    @app.get("/shares/<slug>/")
    def serve_share_index(slug: str) -> Response:
        return serve_share_asset(f"{slug}/index.html")

    @app.get("/shares/<path:relpath>")
    def serve_share_asset(relpath: str) -> Response:
        clean = relpath.strip("/")
        if not clean:
            return Response(status=404)
        base = shares_root.resolve()
        target = (base / clean).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return Response(status=403)
        if target.is_dir():
            target = (target / "index.html").resolve()
        if not target.is_file():
            return Response(status=404)
        ext = target.suffix.lower()
        video_mime = _SHARE_VIDEO_MIME.get(ext)
        if video_mime is not None:
            rel_safe = target.relative_to(base).as_posix()
            resp = serve_range_file(
                shares_root,
                rel_safe,
                mimetype=video_mime,
                cache_control=_IMMUTABLE_CACHE_CONTROL,
            )
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
            return resp
        mime = _SHARE_MIME.get(ext, "application/octet-stream")
        resp = Response(target.read_bytes(), status=200, mimetype=mime)
        if ext in _IMMUTABLE_ASSET_EXTS:
            resp.headers["Cache-Control"] = _IMMUTABLE_CACHE_CONTROL
        else:
            resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    return app


def main() -> None:
    root = default_cam_root()
    app = create_shares_app(root)
    run_wsgi_service(
        service_name="shares",
        app=app,
        root_dir=root,
        priority="below_normal",
        low_io=True,
    )


if __name__ == "__main__":
    main()
