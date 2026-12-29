"""Shared per-serial ADB session pool with locking, TCP WoL polling, and idle-disconnect timers.

Single source of truth for ADB device session ownership across FireTvAdbController,
GymDisplayController, ShowDirector, and HouseAudioManager. Prevents concurrent callers
from tearing down each other's ADB sessions while ensuring Fire OS targets never keep
indefinite idle TCP sockets open into deep sleep (which wedges adbd).
"""
from __future__ import annotations

import contextlib
import socket
import threading
import time
from typing import Callable, Iterator


def parse_serial_host_port(serial: str) -> tuple[str, int | None]:
    clean = str(serial or "").strip()
    if ":" not in clean:
        return clean, None
    host, _, port_s = clean.rpartition(":")
    if host and port_s.isdigit():
        return host, int(port_s)
    return clean, None


def tcp_port_open(host: str, port: int, *, timeout: float = 0.45) -> bool:
    if not host or port <= 0:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=max(0.05, float(timeout))):
            return True
    except OSError:
        return False


def wait_for_tcp_port(
    host: str,
    port: int,
    *,
    timeout_sec: float = 3.0,
    interval_sec: float = 0.25,
    probe_timeout: float = 0.45,
    cancel_ev: threading.Event | None = None,
) -> bool:
    """Poll TCP reachability at short intervals after WoL instead of fixed blind sleeps."""
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while True:
        if cancel_ev is not None and cancel_ev.is_set():
            return False
        if tcp_port_open(host, port, timeout=probe_timeout):
            return True
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            return False
        sleep_s = min(max(0.05, float(interval_sec)), rem)
        if cancel_ev is not None:
            if cancel_ev.wait(sleep_s):
                return False
        else:
            time.sleep(sleep_s)


class AdbDevicePool:
    """Per-serial RLock + ref-counted warm session + debounced idle-disconnect timer."""

    def __init__(self) -> None:
        self._meta_lock = threading.Lock()
        self._locks: dict[str, threading.RLock] = {}
        self._active_depth: dict[str, int] = {}
        self._idle_timers: dict[str, threading.Timer] = {}

    def lock_for(self, serial: str) -> threading.RLock:
        key = str(serial or "").strip() or "_default"
        with self._meta_lock:
            lk = self._locks.get(key)
            if lk is None:
                lk = threading.RLock()
                self._locks[key] = lk
            return lk

    def cancel_idle_disconnect(self, serial: str) -> None:
        key = str(serial or "").strip()
        if not key:
            return
        with self._meta_lock:
            tmr = self._idle_timers.pop(key, None)
        if tmr is not None:
            try:
                tmr.cancel()
            except Exception:
                pass

    def schedule_idle_disconnect(
        self,
        serial: str,
        disconnect_fn: Callable[[str], None],
        *,
        delay_sec: float = 25.0,
    ) -> None:
        key = str(serial or "").strip()
        if not key:
            return
        self.cancel_idle_disconnect(key)
        delay = max(0.0, float(delay_sec))
        if delay <= 0.0:
            lk = self.lock_for(key)
            with lk:
                with self._meta_lock:
                    if self._active_depth.get(key, 0) > 0:
                        return
                try:
                    disconnect_fn(key)
                except Exception:
                    pass
            return

        def _fire() -> None:
            lk = self.lock_for(key)
            with lk:
                with self._meta_lock:
                    if self._active_depth.get(key, 0) > 0:
                        return
                    self._idle_timers.pop(key, None)
                try:
                    disconnect_fn(key)
                except Exception:
                    pass

        tmr = threading.Timer(delay, _fire)
        tmr.daemon = True
        with self._meta_lock:
            self._idle_timers[key] = tmr
        tmr.start()

    @contextlib.contextmanager
    def session(
        self,
        serial: str,
        *,
        disconnect_fn: Callable[[str], None] | None = None,
        idle_disconnect_sec: float | None = None,
    ) -> Iterator[str]:
        """Serialize access to `serial`, cancel pending disconnect, and release cleanly on exit.

        `idle_disconnect_sec`:
          - `None`: do not auto-disconnect on exit (caller manages disconnect)
          - `0.0`: disconnect immediately on outermost exit
          - `> 0.0`: schedule debounced idle disconnect on outermost exit
        """
        key = str(serial or "").strip()
        lk = self.lock_for(key)
        with lk:
            if key:
                self.cancel_idle_disconnect(key)
                with self._meta_lock:
                    self._active_depth[key] = self._active_depth.get(key, 0) + 1
            try:
                yield key
            finally:
                outermost = False
                if key:
                    with self._meta_lock:
                        depth = max(0, self._active_depth.get(key, 1) - 1)
                        self._active_depth[key] = depth
                        outermost = depth == 0
                if outermost and key and disconnect_fn is not None and idle_disconnect_sec is not None:
                    if idle_disconnect_sec <= 0.0:
                        try:
                            disconnect_fn(key)
                        except Exception:
                            pass
                    else:
                        self.schedule_idle_disconnect(key, disconnect_fn, delay_sec=idle_disconnect_sec)
