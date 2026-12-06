"""v3.4.1: schnellerer Start – seltene Teile erst bei Bedarf bzw. im Hintergrund laden; Startbild unter Windows."""

import json
import os
import subprocess
import sys

HEAVY = ["ftplib", "ssl", "tarfile", "urllib.request", "http.client", "xml.etree.ElementTree",
         "panepilot.phototags", "panepilot.doctags", "panepilot.videotags", "panepilot.tags", "panepilot.remotefs",
         "panepilot.archives", "panepilot.archivefs", "panepilot.archivewrite", "panepilot.metaprofile",
         "panepilot.servers", "panepilot.updatecheck", "panepilot.netutil"]

SCRIPT = r"""
import json, sys
from PySide6.QtWidgets import QApplication
app = QApplication([])
from panepilot.mainwindow import MainWindow
w = MainWindow()
w.show()
app.processEvents()
print(json.dumps([m for m in HEAVY if m in sys.modules]))
w._skip_save_state = True
w.close()
"""


def test_startup_does_not_load_rare_parts(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PANEPILOT_CONFIG_DIR=str(tmp_path / "cfg"),
               XDG_CONFIG_HOME=str(tmp_path / "xdg"), HOME=os.environ.get("HOME", str(tmp_path)))
    src = os.path.join(os.path.dirname(__file__), "..", "src")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src, env.get("PYTHONPATH", "")) if p)
    code = "HEAVY = " + repr(HEAVY) + SCRIPT
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    loaded = json.loads(out.stdout.strip().splitlines()[-1])
    assert loaded == [], loaded


def test_lazy_module_proxy(monkeypatch):
    from panepilot.lazymod import lazy

    m = lazy("panepilot.uris")
    assert m.is_remote_uri("sftp://x") and not m.is_remote_uri("/home")
    monkeypatch.setattr(m, "SCHEMES", ("x://",))
    import panepilot.uris as real

    assert real.SCHEMES == ("x://",)
    assert "lazy module" in repr(m)


def test_preload_loads_in_background():
    from panepilot import lazymod

    th = lazymod.preload(("panepilot.archives", "panepilot.gibtsnicht"))
    th.join(timeout=60)
    assert not th.is_alive() and "panepilot.archives" in sys.modules


def test_remote_helpers_still_available():
    from panepilot import remotefs, uris

    assert remotefs.is_remote_uri is uris.is_remote_uri and remotefs.SCHEMES == uris.SCHEMES


def test_server_store_on_demand(qapp):
    from panepilot.mainwindow import MainWindow

    w = MainWindow()
    try:
        assert w._server_store is None
        store = w.server_store
        assert store is w.server_store and w._server_store is store
    finally:
        w._skip_save_state = True
        w.close()


def test_close_splash_without_pyinstaller():
    from panepilot.app import close_splash

    close_splash()  # kein pyi_splash außerhalb des Windows-Pakets: still nichts tun
