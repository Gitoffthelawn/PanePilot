"""Module erst bei der ersten Benutzung laden (v3.4.1, schnellerer Start).

``archives = lazy("panepilot.archives")`` verhält sich wie das Modul selbst, lädt es aber erst beim ersten
Zugriff auf ein Attribut. Nach dem Start lädt ``preload()`` die üblichen Kandidaten im Hintergrund vor.
"""

from __future__ import annotations

import importlib
import threading

_lock = threading.RLock()


class LazyModule:
    __slots__ = ("_lazy_name", "_lazy_mod")

    def __init__(self, name: str) -> None:
        object.__setattr__(self, "_lazy_name", name)
        object.__setattr__(self, "_lazy_mod", None)

    def _lazy_load(self):
        mod = object.__getattribute__(self, "_lazy_mod")
        if mod is None:
            with _lock:
                mod = importlib.import_module(object.__getattribute__(self, "_lazy_name"))
            object.__setattr__(self, "_lazy_mod", mod)
        return mod

    def __getattr__(self, attr):
        return getattr(self._lazy_load(), attr)

    def __setattr__(self, attr, value) -> None:  # z. B. monkeypatch in Tests
        setattr(self._lazy_load(), attr, value)

    def __delattr__(self, attr) -> None:
        delattr(self._lazy_load(), attr)

    def __dir__(self):
        return dir(self._lazy_load())

    def __repr__(self) -> str:
        return f"<lazy module {object.__getattribute__(self, '_lazy_name')}>"


def lazy(name: str) -> LazyModule:
    return LazyModule(name)


# Nach dem Start im Hintergrund vorladen (Reihenfolge: was am ehesten gebraucht wird, zuerst)
PRELOAD = (
    "panepilot.archives", "panepilot.archivefs", "panepilot.archivewrite",
    "panepilot.remotefs", "panepilot.servers",
    "panepilot.tags", "panepilot.phototags", "panepilot.doctags", "panepilot.videotags", "panepilot.metaprofile",
    "panepilot.updatecheck", "panepilot.netutil",
)


def preload(names=PRELOAD) -> threading.Thread:
    """Module im Hintergrund laden, damit die erste Benutzung nicht wartet. Fehler werden ignoriert."""

    def work() -> None:
        import time

        for name in names:
            try:
                with _lock:
                    importlib.import_module(name)
            except Exception:  # noqa: BLE001 – fehlt etwas, kommt die Meldung bei der echten Benutzung
                pass
            time.sleep(0.01)  # der Oberfläche Luft lassen

    thread = threading.Thread(target=work, name="panepilot-preload", daemon=True)
    thread.start()
    return thread
