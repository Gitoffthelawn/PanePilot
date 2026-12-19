"""v3.4.2: Nicht erreichbare Netzwerkpfade halten Start und Ordnerwechsel nicht mehr auf (L-4470 ff.)."""

import os
import threading
import time

import pytest

from panepilot import netcheck


@pytest.fixture
def fake_net(tmp_path, monkeypatch):
    """Ein Ordner gilt als Netzwerk-Freigabe; solange `hang` gesetzt ist, antwortet sie nicht."""
    share = tmp_path / "share"
    (share / "sub").mkdir(parents=True)
    (share / "sub" / "datei.txt").write_text("x")
    release = threading.Event()
    state = {"hang": True}

    def probe(root):
        if state["hang"]:
            release.wait(30)
        return os.path.isdir(root)

    def net_root(path):
        p = os.path.normpath(str(path))
        return str(share) if p == str(share) or p.startswith(str(share) + os.sep) else None

    monkeypatch.setattr(netcheck, "_probe", probe)
    monkeypatch.setattr(netcheck, "net_root", net_root)
    monkeypatch.setattr(netcheck, "_pending", {})
    netcheck.set_timeout(1)
    yield share, state, release
    release.set()
    netcheck.set_timeout(netcheck.DEFAULT_TIMEOUT)


def _window():
    from panepilot.mainwindow import MainWindow

    w = MainWindow()
    w._skip_save_state = True
    netcheck.set_timeout(1)  # das Fenster übernimmt beim Anlegen die Einstellung (3 s)
    return w


def test_linux_mount_detection():
    mounts = netcheck.linux_mounts(
        "/dev/sda1 / ext4 rw 0 0\n"
        "//nas/daten /mnt/nas cifs rw 0 0\n"
        "nas:/export /mnt/nfs nfs4 rw 0 0\n"
        "gvfsd-fuse /run/user/1000/gvfs fuse.gvfsd-fuse rw 0 0\n"
        "//nas/mit\\040leer /mnt/mit\\040leer cifs rw 0 0\n"
        "/dev/sdb1 /mnt/nas/usb ext4 rw 0 0\n")
    root = netcheck.linux_net_root
    assert root("/home/user/x", mounts) is None
    assert root("/mnt/nas", mounts) == "/mnt/nas"
    assert root("/mnt/nas/a/b", mounts) == "/mnt/nas"
    assert root("/mnt/nasx/a", mounts) is None  # nur ganze Ordnernamen
    assert root("/mnt/nfs/a", mounts) == "/mnt/nfs"
    assert root("/mnt/mit leer/a", mounts) == "/mnt/mit leer"
    assert root("/mnt/nas/usb/a", mounts) is None  # lokale Platte unterhalb der Freigabe
    assert root("/run/user/1000/gvfs/smb-share:server=nas,share=daten/a", mounts) == \
        "/run/user/1000/gvfs/smb-share:server=nas,share=daten"
    assert root("/run/user/1000/gvfs", mounts) is None


def test_timeout_setting_clamped():
    try:
        netcheck.set_timeout(0)
        assert netcheck.timeout() == netcheck.MIN_TIMEOUT
        netcheck.set_timeout(500)
        assert netcheck.timeout() == netcheck.MAX_TIMEOUT
        netcheck.set_timeout("kaputt")
        assert netcheck.timeout() == netcheck.DEFAULT_TIMEOUT == 3
    finally:
        netcheck.set_timeout(netcheck.DEFAULT_TIMEOUT)


def test_reachable_waits_at_most_timeout(fake_net, tmp_path):
    share, state, release = fake_net
    assert netcheck.reachable(str(tmp_path)) is True  # lokal: keine Prüfung
    t0 = time.monotonic()
    assert netcheck.reachable(str(share / "sub")) is False
    assert time.monotonic() - t0 < 2.5
    threads = [t for t in threading.enumerate() if t.name == "panepilot-netcheck"]
    assert netcheck.reachable(str(share)) is False
    # solange die erste Prüfung noch hängt, startet keine weitere
    assert len([t for t in threading.enumerate() if t.name == "panepilot-netcheck"]) == len(threads)
    state["hang"] = False
    release.set()
    time.sleep(0.2)
    assert netcheck.reachable(str(share / "sub")) is True


def test_start_on_unreachable_share_opens_home(qapp, fake_net):
    from panepilot.paneltabs import TabState

    share, state, release = fake_net
    w = _window()
    try:
        panel = w.sides["left"].panel
        path = str(share / "sub")
        st = TabState(path, [str(share), path], 1)
        t0 = time.monotonic()
        panel.restore_tabs({"tabs": [st.to_dict()], "current": 0})
        assert time.monotonic() - t0 < 3.5  # vorher: Warten bis das System aufgibt, je Zugriff
        assert os.path.normpath(panel.current_path) == os.path.normpath(os.path.expanduser("~"))
        assert "nicht erreichbar" in w.statusBar().currentMessage()
        assert str(share) in w.statusBar().currentMessage()
        # Freigabe wieder da: „Zurück“ führt zum gemerkten Ordner
        state["hang"] = False
        release.set()
        time.sleep(0.2)
        panel.back()
        assert os.path.normpath(panel.current_path) == os.path.normpath(path)
    finally:
        w.close()


def test_navigate_to_unreachable_share_keeps_folder(qapp, fake_net, tree):
    share, state, release = fake_net
    w = _window()
    try:
        panel = w.sides["left"].panel
        panel.navigate(str(tree / "a"))
        t0 = time.monotonic()
        assert panel.navigate(str(share / "sub")) is False
        assert time.monotonic() - t0 < 2.5
        assert os.path.normpath(panel.current_path) == os.path.normpath(str(tree / "a"))
        assert w.statusBar().currentMessage() == f"{share} ist nicht erreichbar."
    finally:
        w.close()


def test_refresh_on_vanished_share_keeps_list(qapp, fake_net):
    share, state, release = fake_net
    state["hang"] = False
    w = _window()
    try:
        panel = w.sides["left"].panel
        assert panel.navigate(str(share / "sub"))
        state["hang"] = True
        netcheck._pending.clear()
        panel.refresh()
        assert os.path.normpath(panel.current_path) == os.path.normpath(str(share / "sub"))
        assert [e.name for e in panel.model.entries() if not e.is_parent] == ["datei.txt"]
        assert "nicht erreichbar" in w.statusBar().currentMessage()
    finally:
        w.close()


def test_settings_net_timeout(qapp):
    from panepilot.settingsdialog import SettingsDialog

    w = _window()
    try:
        assert w.settings.get("net_timeout") == 3
        netcheck.set_timeout(3)
        dlg = SettingsDialog(w)
        assert dlg.net_timeout.value() == 3
        assert (dlg.net_timeout.minimum(), dlg.net_timeout.maximum()) == (1, 60)
        dlg.net_timeout.setValue(7)
        dlg.accept()
        assert w.settings.get("net_timeout") == 7 and netcheck.timeout() == 7
    finally:
        netcheck.set_timeout(netcheck.DEFAULT_TIMEOUT)
        w.close()


def test_net_timeout_spin_ignores_wheel(qapp):
    """Mausrad: Das Zahlenfeld verstellt sich nicht, wenn der Zeiger nur darüber hinwegrollt."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    from panepilot.settingsdialog import SettingsDialog

    w = _window()
    try:
        dlg = SettingsDialog(w)
        spin = dlg.net_timeout
        before = spin.value()
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(spin, ev)
        assert spin.value() == before
        dlg.reject()
    finally:
        w.close()


def test_windows_net_root(monkeypatch):
    from panepilot import winsys

    monkeypatch.setattr(netcheck, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "is_network_path", lambda p: p[:1].upper() == "N")
    assert netcheck.net_root("\\\\nas\\daten\\a\\b") == "\\\\nas\\daten"
    assert netcheck.net_root("//nas/daten/a") == "\\\\nas\\daten"
    assert netcheck.net_root("N:\\Projekte\\x") == "N:\\"
    assert netcheck.net_root("C:\\Users\\x") is None
    assert netcheck.net_root("\\\\nas") is None  # nur der Server: Freigabenliste, keine Prüfung
