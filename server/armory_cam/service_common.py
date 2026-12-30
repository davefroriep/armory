"""Shared HTTP middleware, port registry, non-inheritable WSGI server, and logging for discrete Armory services."""

from __future__ import annotations

from datetime import datetime
import faulthandler
import logging
import logging.handlers
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Any, Callable, TextIO
import urllib.parse

from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.serving import ThreadedWSGIServer

try:
    from .file_locks import set_process_priority
except ImportError:
    from file_locks import set_process_priority  # type: ignore[no-redef]


DEFAULT_SERVICE_PORTS: dict[str, int] = {
    "gateway": 8766,
    "voice": 8768,
    "clips": 8769,
    "recorder": 8770,
    "supervisor": 8771,
    "hub": 8772,
    "legacy": 8773,
    "photo_vault": 8774,
    "shares": 8775,
}

SERVICE_PORT_ENV: dict[str, str] = {
    "gateway": "ARMORY_GATEWAY_PORT",
    "voice": "ARMORY_VOICE_PORT",
    "clips": "ARMORY_CLIPS_PORT",
    "recorder": "ARMORY_RECORDER_PORT",
    "supervisor": "ARMORY_SUPERVISOR_PORT",
    "hub": "ARMORY_HUB_PORT",
    "legacy": "ARMORY_LEGACY_PORT",
    "photo_vault": "ARMORY_PHOTO_VAULT_PORT",
    "shares": "ARMORY_SHARES_PORT",
}

_FAULT_LOG_LOCK = threading.Lock()
_FAULT_LOG_FH: TextIO | None = None
_FAULT_LOG_PATH: Path | None = None
_MAX_FAULT_LOG_BYTES = 2 * 1024 * 1024


def enable_service_faulthandler(root_dir: Path, service_name: str) -> Path | None:
    """Arm CPython `faulthandler` into `<root_dir>/logs/<service_name>_fault.log` for native C/CUDA/ONNX faults."""
    global _FAULT_LOG_FH, _FAULT_LOG_PATH
    with _FAULT_LOG_LOCK:
        try:
            logs_dir = Path(root_dir) / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            fault_path = logs_dir / f"{service_name}_fault.log"
            if _FAULT_LOG_FH is not None and _FAULT_LOG_PATH == fault_path and not _FAULT_LOG_FH.closed:
                if not faulthandler.is_enabled():
                    faulthandler.enable(file=_FAULT_LOG_FH, all_threads=True)
                return fault_path
            if _FAULT_LOG_FH is not None:
                try:
                    if faulthandler.is_enabled():
                        faulthandler.disable()
                except Exception:
                    pass
                try:
                    _FAULT_LOG_FH.close()
                except Exception:
                    pass
                _FAULT_LOG_FH = None
            try:
                if fault_path.is_file() and fault_path.stat().st_size > _MAX_FAULT_LOG_BYTES:
                    prev = fault_path.with_name(f"{fault_path.name}.prev")
                    prev.unlink(missing_ok=True)
                    fault_path.replace(prev)
            except OSError:
                pass
            fh = open(fault_path, "a", encoding="utf-8", buffering=1)
            banner = (
                f"\n=== [{datetime.now().astimezone().isoformat(timespec='seconds')}] "
                f"faulthandler armed for {service_name} (pid={os.getpid()}) ===\n"
            )
            fh.write(banner)
            fh.flush()
            faulthandler.enable(file=fh, all_threads=True)
            _FAULT_LOG_FH = fh
            _FAULT_LOG_PATH = fault_path
            return fault_path
        except Exception:
            return None


def disable_service_faulthandler() -> None:
    """Disarm `faulthandler` and close the persistent fault log handle cleanly on shutdown."""
    global _FAULT_LOG_FH, _FAULT_LOG_PATH
    with _FAULT_LOG_LOCK:
        try:
            if faulthandler.is_enabled():
                faulthandler.disable()
        except Exception:
            pass
        if _FAULT_LOG_FH is not None:
            try:
                _FAULT_LOG_FH.flush()
                _FAULT_LOG_FH.close()
            except Exception:
                pass
            _FAULT_LOG_FH = None
            _FAULT_LOG_PATH = None


def get_service_port(service_name: str) -> int:
    key = SERVICE_PORT_ENV.get(service_name, "")
    if key and os.environ.get(key, "").strip():
        return int(os.environ[key].strip())
    return DEFAULT_SERVICE_PORTS[service_name]


def default_cam_root() -> Path:
    env = os.environ.get("ARMORY_CAM_ROOT", "").strip()
    return Path(env).resolve() if env else Path(r"S:\ArmoryCam").resolve()


def is_allowed_origin(origin: str) -> bool:
    raw = str(origin or "").strip()
    if not raw:
        return True
    if raw in ("capacitor://localhost", "ionic://localhost"):
        return True
    try:
        u = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    host = u.hostname.lower().rstrip(".")
    host_bare = host.strip("[]")
    if host_bare in ("localhost", "127.0.0.1", "::1") or host_bare.endswith((".local", ".home.arpa", ".ts.net")):
        return True
    if host_bare.startswith("fd7a:115c:a1e0:"):
        return True
    parts = host_bare.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        a, b = int(parts[0]), int(parts[1])
        if (
            a == 10
            or (a == 192 and b == 168)
            or (a == 172 and 16 <= b <= 31)
            or (a == 100 and 64 <= b <= 127)
        ):
            return True
    return False


def is_loopback_request() -> bool:
    addr = (request.remote_addr or "").strip()
    return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def effective_client_ip() -> str:
    """Return real client IP behind `armory_gateway.mjs` while refusing untrusted external spoofing."""
    if is_loopback_request():
        gw_ip = (request.headers.get("X-Armory-Client-Ip") or "").strip()
        if gw_ip:
            return gw_ip
    return (request.remote_addr or "").strip()


def parse_http_range(range_header: str | None, file_size: int) -> tuple[int, int] | None | str:
    if not range_header:
        return None
    val = range_header.strip()
    if not val.startswith("bytes="):
        return "invalid"
    spec = val[len("bytes=") :].split(",")[0].strip()
    if "-" not in spec:
        return "invalid"
    left, right = spec.split("-", 1)
    try:
        if left == "":
            suffix = int(right)
            if suffix <= 0:
                return "invalid"
            start = max(0, file_size - suffix)
            end = file_size - 1
        elif right == "":
            start = int(left)
            end = file_size - 1
        else:
            start = int(left)
            end = min(int(right), file_size - 1)
    except ValueError:
        return "invalid"
    if start < 0 or end < start or start >= file_size:
        return "invalid"
    return (start, end)


def serve_range_file(
    root: Path,
    relpath: str,
    *,
    mimetype: str = "video/mp4",
    cache_control: str = "no-store",
) -> Response:
    base = root.resolve()
    target = (base / relpath).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return Response(status=403)
    if not target.is_file():
        return Response(status=404)

    size = target.stat().st_size
    parsed = parse_http_range(request.headers.get("Range"), size)
    if parsed == "invalid":
        resp = Response(status=416)
        resp.headers["Content-Range"] = f"bytes */{size}"
        resp.headers["Accept-Ranges"] = "bytes"
        return resp

    start, end = (0, size - 1) if parsed is None else parsed
    length = end - start + 1

    def generate():
        remaining = length
        with target.open("rb") as fh:
            fh.seek(start)
            while remaining > 0:
                chunk = fh.read(min(65_536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    status = 200 if parsed is None else 206
    resp = Response(generate(), status=status, mimetype=mimetype, direct_passthrough=True)
    resp.headers["Accept-Ranges"] = "bytes"
    resp.headers["Cache-Control"] = cache_control
    resp.headers["Content-Length"] = str(length)
    if parsed is not None:
        resp.headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return resp


def install_common_middleware(
    app: Flask,
    service_name: str,
    *,
    started_mono: float | None = None,
    extra_health_fn: Callable[[], dict[str, Any]] | None = None,
    prepare_shutdown_fn: Callable[[], None] | None = None,
    allow_methods: str = "GET, POST, PUT, PATCH, DELETE, OPTIONS",
) -> None:
    t0 = time.monotonic() if started_mono is None else started_mono
    log = logging.getLogger(f"armory-{service_name}")
    if prepare_shutdown_fn is not None:
        app.extensions["armory_prepare_shutdown"] = prepare_shutdown_fn

    @app.before_request
    def _check_origin_and_internal() -> Response | None:
        if request.path.startswith("/internal/") and not is_loopback_request():
            return jsonify({"ok": False, "error": "Loopback only"}), 403
        origin = (request.headers.get("Origin") or "").strip()
        if request.method in ("POST", "PUT", "DELETE", "PATCH") and origin and not is_allowed_origin(origin):
            return jsonify({"ok": False, "error": "Origin not allowed"}), 403
        return None

    @app.after_request
    def _add_cors(resp: Response) -> Response:
        origin = (request.headers.get("Origin") or "").strip()
        if origin:
            if is_allowed_origin(origin):
                resp.headers["Access-Control-Allow-Origin"] = origin
                resp.headers["Vary"] = "Origin"
        else:
            resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Methods"] = allow_methods
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Range"
        resp.headers["Access-Control-Expose-Headers"] = (
            "Content-Length, Content-Range, Accept-Ranges, X-Stream-Start-Ms, X-Stream-End-Ms"
        )
        return resp

    @app.errorhandler(Exception)
    def _handle_exc(exc: Exception) -> tuple[Response, int] | Response:
        if isinstance(exc, HTTPException):
            code = int(exc.code or 500)
            return jsonify({"ok": False, "error": str(exc.description or exc.name)}), code
        log.exception("Unhandled HTTP error in %s: %s", service_name, exc)
        return jsonify({"ok": False, "error": "Internal server error"}), 500

    @app.route("/<path:dummy>", methods=["OPTIONS"])
    @app.route("/", methods=["OPTIONS"])
    def _handle_options(dummy: str = "") -> Response:
        return Response(status=204)

    @app.get("/internal/health")
    def _internal_health() -> Response:
        extra = extra_health_fn() if extra_health_fn is not None else {}
        return jsonify(
            {
                "ok": True,
                "service": service_name,
                "pid": os.getpid(),
                "uptimeSec": round(time.monotonic() - t0, 2),
                "faulthandlerEnabled": bool(faulthandler.is_enabled()),
                **extra,
            }
        )

    @app.post("/internal/prepare-shutdown")
    def _internal_prepare_shutdown() -> Response:
        prep_fn = app.extensions.get("armory_prepare_shutdown")
        if callable(prep_fn):
            try:
                prep_fn()
            except Exception as exc:
                log.warning("[%s] prepare-shutdown hook error: %s", service_name, exc)
        srv = app.extensions.get("armory_wsgi_server")
        if srv is not None:
            def _stop_srv() -> None:
                time.sleep(0.08)
                try:
                    srv.shutdown()
                except Exception:
                    pass

            threading.Thread(target=_stop_srv, name=f"{service_name}-prep-stop", daemon=True).start()
        return jsonify({"ok": True, "service": service_name, "pid": os.getpid()})


class DaemonThreadedWSGIServer(ThreadedWSGIServer):
    """ThreadedWSGIServer with `daemon_threads=True` and non-inheritable listening socket."""

    daemon_threads = True
    request_queue_size = 64

    def server_bind(self) -> None:
        super().server_bind()
        try:
            os.set_inheritable(self.socket.fileno(), False)
        except Exception:
            pass


def bind_non_inheritable_wsgi_server(host: str, port: int, app: Flask) -> DaemonThreadedWSGIServer:
    return DaemonThreadedWSGIServer(host, int(port), app)


def configure_service_logging(root_dir: Path, service_name: str) -> logging.Logger:
    logs_dir = Path(root_dir) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / f"{service_name}.log"
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        ),
    ]
    # Under armory_supervisor.mjs, stdout is piped to <svc>_stdout.log; skip mirroring
    # Python logger records to stdout so every line isn't written twice to spinning S:\.
    if not os.environ.get("ARMORY_SUPERVISOR_PID", "").strip():
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
        force=True,
    )
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    logger = logging.getLogger(f"armory-{service_name}")

    def _log_sys_exc(exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logger.critical("Uncaught exception in %s", service_name, exc_info=(exc_type, exc_val, exc_tb))

    def _log_thread_exc(args: Any) -> None:
        logger.critical(
            "Uncaught thread exception in %s (%s)",
            service_name,
            getattr(getattr(args, "thread", None), "name", "?"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _log_sys_exc
    threading.excepthook = _log_thread_exc
    return logger


def run_wsgi_service(
    *,
    service_name: str,
    app: Flask,
    host: str = "127.0.0.1",
    port: int | None = None,
    root_dir: Path | None = None,
    priority: str = "normal",
    low_io: bool = False,
    on_start_after_bind: Callable[[], None] | None = None,
    on_stop: Callable[[], None] | None = None,
) -> None:
    eff_root = (root_dir or default_cam_root()).resolve()
    eff_port = int(port if port is not None else get_service_port(service_name))
    fault_path = enable_service_faulthandler(eff_root, service_name)
    log = configure_service_logging(eff_root, service_name)
    if fault_path is not None:
        log.info("[%s] Native faulthandler armed -> %s", service_name, fault_path)
    if set_process_priority(priority, low_io=low_io):
        log.info("[%s] Process priority set to %s (low_io=%s)", service_name, priority, low_io)

    # CRITICAL: Bind TCP port BEFORE starting background hardware threads so a duplicate
    # launch fails fast with EADDRINUSE without opening WASAPI mic, serial, or FFmpeg workers!
    server = bind_non_inheritable_wsgi_server(host, eff_port, app)
    app.extensions["armory_wsgi_server"] = server

    if on_start_after_bind is not None:
        on_start_after_bind()

    def _shutdown(signum: int, _frame: Any) -> None:
        log.info("[%s] Received signal %s; shutting down...", service_name, signum)
        threading.Thread(target=server.shutdown, name=f"{service_name}-shutdown", daemon=True).start()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig_obj = getattr(signal, sig_name, None)
        if sig_obj is not None:
            try:
                signal.signal(sig_obj, _shutdown)
            except (OSError, ValueError):
                pass

    sup_pid_str = os.environ.get("ARMORY_SUPERVISOR_PID", "").strip()
    if sup_pid_str.isdigit() and int(sup_pid_str) > 0:
        sup_pid = int(sup_pid_str)

        def _watch_supervisor_proc() -> None:
            if os.name == "nt":
                import ctypes

                k32 = ctypes.windll.kernel32
                k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
                k32.OpenProcess.restype = ctypes.c_void_p
                k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
                k32.WaitForSingleObject.restype = ctypes.c_ulong
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                h_proc = k32.OpenProcess(0x00100000, 0, sup_pid)  # SYNCHRONIZE
                if not h_proc:
                    return
                try:
                    k32.WaitForSingleObject(h_proc, 0xFFFFFFFF)
                finally:
                    k32.CloseHandle(h_proc)
            else:
                while os.getppid() == sup_pid:
                    time.sleep(1.5)
            log.info("[%s] Supervisor pid=%d exited; shutting down worker cleanly...", service_name, sup_pid)
            try:
                server.shutdown()
            except Exception:
                pass

        threading.Thread(target=_watch_supervisor_proc, name=f"{service_name}-sup-watch", daemon=True).start()

    log.info("[%s] Listening on http://%s:%d (root=%s, pid=%d)", service_name, host, eff_port, eff_root, os.getpid())
    try:
        server.serve_forever()
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        try:
            if on_stop is not None:
                on_stop()
        finally:
            disable_service_faulthandler()
