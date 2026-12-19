"""Netzwerkpfade kurz prüfen, bevor PanePilot sie öffnet (v3.4.2, L-4470).

Eine nicht erreichbare Freigabe lässt jeden Dateizugriff warten, bis das Betriebssystem aufgibt (unter Windows
rund eine Minute). Deshalb prüft PanePilot einen Netzwerkpfad erst in einem Hintergrund-Faden und wartet höchstens
die eingestellte Zeit (Standard 3 s). Antwortet die Freigabe nicht, gilt sie als nicht erreichbar.

Netzwerkpfade sind unter Windows Freigaben (\\\\server\\freigabe\\…) und Netzlaufwerke, unter Linux Ordner
auf eingehängten Netzwerk-Dateisystemen (cifs, nfs, sshfs, Freigaben aus Nautilus/gvfs …).
"""

from __future__ import annotations

import os
import posixpath
import threading
import time

from .platform import IS_WINDOWS

DEFAULT_TIMEOUT = 3
MIN_TIMEOUT = 1
MAX_TIMEOUT = 60

# Dateisystem-Typen, die unter Linux als Netzwerk gelten (aus /proc/self/mounts)
NET_FSTYPES = {
    "cifs", "smb3", "smbfs", "nfs", "nfs4", "ncpfs", "afs", "9p", "ceph", "glusterfs", "davfs", "coda",
    "fuse.sshfs", "sshfs", "fuse.gvfsd-fuse", "fuse.rclone", "fuse.smbnetfs", "fuse.curlftpfs", "fuse.s3fs",
    "fuse.glusterfs", "fuse.davfs2",
}

_timeout = float(DEFAULT_TIMEOUT)
_probe = os.path.isdir  # der eigentliche Zugriff (in Tests ersetzbar)
_pending: dict[str, tuple[threading.Thread, dict]] = {}
_lock = threading.Lock()
_mounts_cache: dict = {"time": 0.0, "mounts": []}


def set_timeout(seconds) -> None:
    """Wartezeit aus den Einstellungen übernehmen (1–60 s)."""
    global _timeout
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        value = DEFAULT_TIMEOUT
    _timeout = float(min(max(value, MIN_TIMEOUT), MAX_TIMEOUT))


def timeout() -> float:
    return _timeout


def _unescape(field: str) -> str:
    # /proc/mounts schreibt Leerzeichen usw. als \040
    return field.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def linux_mounts(text: str | None = None) -> list[tuple[str, str]]:
    """(Einhängepunkt, Typ) aller Dateisysteme – ohne den Pfad selbst anzufassen (der könnte hängen)."""
    now = time.monotonic()
    if text is None:
        if now - _mounts_cache["time"] < 5:
            return _mounts_cache["mounts"]
        try:
            with open("/proc/self/mounts", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            text = ""
        cache = True
    else:
        cache = False
    mounts = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            mounts.append((_unescape(parts[1]), parts[2]))
    if cache:
        _mounts_cache.update(time=now, mounts=mounts)
    return mounts


def linux_net_root(path: str, mounts: list[tuple[str, str]] | None = None) -> str | None:
    """Einhängepunkt des Netzwerk-Dateisystems, auf dem path liegt, sonst None."""
    if not path or not path.startswith("/"):
        return None
    p = posixpath.normpath(path)  # auch unter Windows (Tests) mit „/“
    best, best_type = None, ""
    for point, fstype in (mounts if mounts is not None else linux_mounts()):
        if p == point or p.startswith(point.rstrip("/") + "/"):
            if best is None or len(point) > len(best):
                best, best_type = point, fstype
    if best is not None and best_type in NET_FSTYPES:
        # gvfs: jede Freigabe ist ein eigener Unterordner von …/gvfs
        if best_type == "fuse.gvfsd-fuse":
            rest = p[len(best):].strip("/").split("/")
            if rest and rest[0]:
                return posixpath.join(best, rest[0])
            return None  # der gvfs-Ordner selbst ist lokal
        return best
    return None


def net_root(path: str) -> str | None:
    """Wurzel des Netzwerkpfads (Freigabe, Netzlaufwerk oder Einhängepunkt), für lokale Pfade None."""
    if not path:
        return None
    if IS_WINDOWS:
        from . import winsys

        root = winsys.share_root(path)
        if root is not None:
            return root
        if len(path) >= 2 and path[1] == ":" and winsys.is_network_path(path):
            return path[0].upper() + ":\\"
        return None
    return linux_net_root(path)


def reachable(path: str, wait: float | None = None) -> bool:
    """False nur, wenn der Netzwerkpfad nicht innerhalb der Wartezeit antwortet. Lokale Pfade sind immer True.
    Antwortet die Freigabe schnell mit „gibt es nicht“ oder „keine Berechtigung“, ist das True – die
    Fehlermeldung bzw. Anmeldung kommt dann wie bisher beim Öffnen."""
    root = net_root(path)
    if root is None:
        return True
    limit = _timeout if wait is None else wait
    key = root.casefold() if IS_WINDOWS else root
    with _lock:
        running = _pending.get(key)
        if running is None or not running[0].is_alive():
            result: dict = {}

            def probe() -> None:
                try:
                    _probe(root)
                except Exception:  # noqa: BLE001
                    pass
                result["done"] = True

            thread = threading.Thread(target=probe, name="panepilot-netcheck", daemon=True)
            running = (thread, result)
            _pending[key] = running
            thread.start()
    thread, result = running
    thread.join(limit)  # hängt die Freigabe, wartet niemand länger; der Faden endet, wenn das System aufgibt
    return bool(result.get("done"))
