"""v3.4.4: „Öffnen mit“ unter Windows auch bei Leerzeichen, „Öffnen mit“ in den Eigenschaften (L-4490 ff.)."""

import os
import sys
import time

import pytest

from panepilot import winsys

only_windows = pytest.mark.skipif(not sys.platform.startswith("win"), reason="nur Windows")
only_linux = pytest.mark.skipif(sys.platform.startswith("win"), reason="nur Linux")


def test_unquoted_program_path_with_spaces():  # L-4491: Eintrag „Program“
    exe = "C:\\Program Files\\Mind Map\\map.exe"
    assert winsys.split_app_command(exe + " %1") == [exe, "%1"]
    assert winsys.split_app_command(f'"{exe}" "%1"') == [exe, "%1"]
    assert winsys.split_app_command(exe) == [exe]
    assert winsys.split_app_command("C:\\P\\a.exe C:\\x y.exe")[0] == "C:\\P\\a.exe"
    assert winsys.split_app_command('%ProgramFiles%\\A B\\a.EXE /x "%1"')[1:] == ["/x", "%1"]
    assert winsys.split_app_command("notepad.exe %1") == ["notepad.exe", "%1"]
    assert winsys.build_args(exe + " %1", ["C:\\a b.mmap"]) == [[exe, "C:\\a b.mmap"]]
    assert winsys._exe_of(exe + ' "%1"') == exe


def _props(paths, **kw):
    from panepilot.propdialog import PropertiesDialog

    return PropertiesDialog(None, [str(p) for p in paths], **kw)


def test_open_with_row_only_for_files_of_one_type(qapp, tmp_path, monkeypatch):  # L-4492/L-4495
    a, b, c = tmp_path / "a b.txt", tmp_path / "c.TXT", tmp_path / "d.pdf"
    for f in (a, b, c):
        f.write_text("x")
    for paths, kw, shown in (([a], {}, True), ([a, b], {}, True), ([a, c], {}, False), ([tmp_path], {}, False),
                             ([a, tmp_path], {}, False), ([a], {"read_only": True}, False)):
        dlg = _props(paths, **kw)
        assert hasattr(dlg, "app_button") is shown, paths
        dlg.close()


@only_linux
def test_linux_change_default_app(qapp, tmp_path, monkeypatch):  # L-4494
    from panepilot import apps, dialogs

    f = tmp_path / "a.txt"
    f.write_text("x")
    one, two = apps.DesktopApp("one.desktop", "Eins", "one"), apps.DesktopApp("two.desktop", "Zwei", "two")
    state = {"id": ""}
    monkeypatch.setattr(apps, "all_apps", lambda: [one, two])
    monkeypatch.setattr(apps, "default_app_id", lambda mime: state["id"])
    monkeypatch.setattr(apps, "set_default_app", lambda app, mime: state.update(id=app.id, mime=mime) or True)
    monkeypatch.setattr(apps, "launch", lambda *a: pytest.fail("Datei darf nicht geöffnet werden"))
    dlg = _props([f])
    assert dlg.app_label.text() == "kein Standardprogramm"

    def choose(d):
        assert d.make_default.isHidden()
        d.list.setCurrentRow(1)
        return d.DialogCode.Accepted

    monkeypatch.setattr(dialogs.OpenWithDialog, "exec", choose)
    dlg.app_button.click()
    assert state == {"id": "two.desktop", "mime": "text/plain"} and dlg.app_label.text() == "Zwei"
    monkeypatch.setattr(dialogs.OpenWithDialog, "exec", lambda d: d.DialogCode.Rejected)
    dlg.app_button.click()
    assert dlg.app_label.text() == "Zwei"
    preselect = dialogs.OpenWithDialog(None, [one, two], "a.txt", default_for=".txt", current="two.desktop")
    assert preselect.selected_app() is two
    dlg.close()


@only_windows
def test_win_default_app(tmp_path):  # L-4492
    app = winsys.default_app("C:\\x y\\a.txt")
    assert app is not None and app.name and "notepad" in (app.exe or app.name).lower()
    assert winsys.default_app("C:\\x\\a.ppgibtsnicht") is None
    assert winsys.default_app("C:\\x\\ohne") is None


@only_windows
def test_win_change_default_app_runs_in_background(qapp, tmp_path, monkeypatch):  # L-4493
    f = tmp_path / "a b.txt"
    f.write_text("x")
    calls, fallback = [], []
    result = {"ok": True}

    def choose(path, hwnd):
        calls.append((path, bool(hwnd)))
        time.sleep(0.2)
        return result["ok"]

    monkeypatch.setattr(winsys, "choose_default_app", choose)
    monkeypatch.setattr(winsys, "open_as_dialog", lambda p, h=0: fallback.append(p) or True)
    dlg = _props([f])
    for ok, n in ((True, 0), (False, 1)):
        result["ok"] = ok
        dlg.app_button.click()
        assert not dlg.app_button.isEnabled()
        end = time.monotonic() + 5
        while not dlg.app_button.isEnabled() and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.01)
        assert dlg.app_button.isEnabled() and len(fallback) == n
    assert calls == [(str(f), True)] * 2
    dlg.close()


@only_windows
def test_win_real_windows_appear(tmp_path):  # L-4490/L-4493: echte Windows-Fenster, Pfad mit Leerzeichen
    import subprocess
    import threading

    def running() -> bool:
        out = subprocess.run(["tasklist", "/fi", "imagename eq OpenWith.exe", "/nh"], capture_output=True, text=True)
        return "OpenWith.exe" in out.stdout

    def wait(cond) -> bool:
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.3)
        return False

    def kill() -> None:
        subprocess.run(["taskkill", "/f", "/im", "OpenWith.exe"], capture_output=True)

    f = tmp_path / "Org Chart (1).txt"
    f.write_text("x")
    kill()
    assert " " in os.path.basename(str(f))
    try:
        assert winsys.open_as_dialog(str(f))
        assert wait(running)
        kill()
        assert wait(lambda: not running())
        threading.Thread(target=winsys.choose_default_app, args=(str(f),), daemon=True).start()
        assert wait(running)
    finally:
        kill()
