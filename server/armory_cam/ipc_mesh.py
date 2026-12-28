"""Ultra-low-latency (<1 ms) persistent HTTP/1.1 keep-alive loopback IPC mesh for Armory services."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import logging
import threading
from typing import Any
import urllib.parse

try:
    from .service_common import get_service_port
except ImportError:
    from service_common import get_service_port  # type: ignore[no-redef]


class LoopbackMeshClient:
    """Thread-local HTTP/1.1 keep-alive client to `127.0.0.1:<port>/internal/...`."""

    def __init__(self) -> None:
        self._tls = threading.local()
        self._async_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="armory-ipc")
        self.log = logging.getLogger("armory-ipc")

    def _conns(self) -> dict[tuple[str, int], http.client.HTTPConnection]:
        conns = getattr(self._tls, "conns", None)
        if conns is None:
            conns = {}
            self._tls.conns = conns
        return conns

    def _request_raw(
        self,
        service: str,
        method: str,
        path: str,
        *,
        body_bytes: bytes | None = None,
        content_type: str = "application/json",
        timeout: float = 1.5,
    ) -> tuple[int, dict[str, str], bytes] | None:
        port = get_service_port(service)
        key = (service, port)
        conns = self._conns()
        headers = {
            "Connection": "keep-alive",
            "Accept": "application/json, application/octet-stream",
        }
        if body_bytes is not None:
            headers["Content-Type"] = content_type
            headers["Content-Length"] = str(len(body_bytes))

        idempotent = method.upper() in ("GET", "HEAD", "OPTIONS")
        for attempt in range(2):
            conn = conns.get(key)
            reused = conn is not None
            try:
                if conn is None:
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
                    conns[key] = conn
                else:
                    conn.timeout = timeout
                    if conn.sock is not None:
                        conn.sock.settimeout(timeout)
                conn.request(method, path, body=body_bytes, headers=headers)
                resp = conn.getresponse()
                resp_hdrs = {str(k).lower(): str(v) for k, v in resp.getheaders()}
                raw = resp.read()
                return (int(resp.status), resp_hdrs, raw)
            except TimeoutError:
                stale = conns.pop(key, None)
                if stale is not None:
                    try:
                        stale.close()
                    except Exception:
                        pass
                # Never blindly retry non-idempotent POST/DELETE commands after a read timeout
                if not idempotent or attempt == 1:
                    return None
            except (
                http.client.HTTPException,
                ConnectionError,
                OSError,
            ):
                stale = conns.pop(key, None)
                if stale is not None:
                    try:
                        stale.close()
                    except Exception:
                        pass
                # For non-idempotent requests, only retry if a reused keep-alive socket was stale
                if (not idempotent and not reused) or attempt == 1:
                    return None
        return None

    def get_json(
        self,
        service: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        timeout: float = 1.5,
        default: Any = None,
    ) -> Any:
        full_path = path
        if params:
            qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
            if qs:
                full_path = f"{path}{'&' if '?' in path else '?'}{qs}"
        res = self._request_raw(service, "GET", full_path, timeout=timeout)
        if res is None:
            return default
        status, _hdrs, raw = res
        if status < 200 or status >= 300:
            return default
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return default

    def post_json(
        self,
        service: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 2.0,
        default: Any = None,
    ) -> Any:
        payload = json.dumps(body or {}).encode("utf-8")
        res = self._request_raw(
            service,
            "POST",
            path,
            body_bytes=payload,
            content_type="application/json",
            timeout=timeout,
        )
        if res is None:
            return default
        status, _hdrs, raw = res
        if status < 200 or status >= 300:
            try:
                parsed = json.loads(raw.decode("utf-8"))
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
            return default
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return default

    def post_json_bytes(
        self,
        service: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 10.0,
    ) -> tuple[int, dict[str, str], bytes] | None:
        payload = json.dumps(body or {}).encode("utf-8")
        return self._request_raw(
            service,
            "POST",
            path,
            body_bytes=payload,
            content_type="application/json",
            timeout=timeout,
        )

    def post_bytes_json(
        self,
        service: str,
        path: str,
        data: bytes,
        *,
        params: dict[str, Any] | None = None,
        content_type: str = "application/octet-stream",
        timeout: float = 8.0,
        default: Any = None,
    ) -> Any:
        full_path = path
        if params:
            qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
            if qs:
                full_path = f"{path}{'&' if '?' in path else '?'}{qs}"
        res = self._request_raw(
            service,
            "POST",
            full_path,
            body_bytes=data,
            content_type=content_type,
            timeout=timeout,
        )
        if res is None:
            return default
        status, _hdrs, raw = res
        if status < 200 or status >= 300:
            return default
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return default

    def fire_and_forget_post(
        self,
        service: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 1.0,
    ) -> None:
        try:
            self._async_pool.submit(self.post_json, service, path, body, timeout=timeout, default=None)
        except Exception:
            pass


MESH = LoopbackMeshClient()
