"""v3.4.0: Zstandard und weitere Archivformate; Spaltenprofile je Fenster nach Neustart."""

import bz2
import gzip
import io
import json
import lzma
import os
import shutil
import subprocess
import tarfile
import zipfile

import pytest

from panepilot import archives as ar
from panepilot import compress

zstd = pytest.mark.skipif(not compress.available("zst"), reason="zstandard fehlt")
need_7z = pytest.mark.skipif(ar.seven_zip() is None, reason="7-Zip fehlt")


def _ctx(progress=None):
    return ar._Ctx(progress or (lambda n, name: None), lambda: False, lambda path, reason: None)


def _src(tmp_path):
    src = tmp_path / "src"
    (src / "unter").mkdir(parents=True)
    (src / "a.txt").write_text("Hallo Zstandard")
    (src / "unter" / "b.bin").write_bytes(os.urandom(5000))
    return src


def test_format_detection():  # L-4400 ff.
    f = ar.archive_format
    assert f("x.tar.zst") == ar.TAR_ZST and f("x.tzst") == ar.TAR_ZST
    assert f("x.tar.lzma") == ar.TAR_LZMA and f("x.tlz") == ar.TAR_LZMA
    assert f("bericht.pdf.zst") == ar.ZST and f("a.gz") == ar.GZ and f("a.bz2") == ar.BZ2
    assert f("a.xz") == ar.XZ and f("a.lzma") == ar.LZMA
    assert f("a.tar.gz") == ar.TAR_GZ and f("a.tgz") == ar.TAR_GZ
    for name in ("a.jar", "b.apk", "c.epub", "d.cbz", "e.xpi", "f.docx", "g.odt"):
        assert f(name) == ar.ZIP and ar.is_container(name)
    assert f("comic.cbr") == ar.RAR and ar.is_container("comic.cbr")
    for ext in ar.SEVEN_READ_FORMATS:
        assert f("x." + ext) == ext
    for name in ("x.iso", "x.deb", "x.rpm", "x.msi", "x.cab", "x.dmg", "x.vhdx"):
        assert ar.is_container(name)
    for name in ("x.zip", "x.tar.zst", "x.zst", "x.arj", "x.lzh", "x.cpio", "x.zipx"):
        assert not ar.is_container(name)
    assert ar.single_name("bericht.pdf.zst") == "bericht.pdf"
    assert ar.archive_stem("fotos.tar.zst") == "fotos"
    assert ar.TAR_ZST in ar.CREATE_FORMATS and ar.FORMAT_EXT[ar.TAR_ZST] == ".tar.zst"


@pytest.mark.parametrize("kind", ["gz", "bz2", "xz", "lzma", pytest.param("zst", marks=zstd)])
def test_compress_roundtrip(tmp_path, kind):
    data = b"PanePilot " * 5000
    p = tmp_path / ("d." + kind)
    with compress.open_write(str(p), kind) as w:
        w.write(data)
    with compress.open_read(str(p), kind) as r:
        assert r.read() == data
    with open(p, "rb") as raw, compress.open_read(raw, kind) as r:
        assert r.read(10) == data[:10]


def test_known_size(tmp_path):
    p = tmp_path / "a.gz"
    p.write_bytes(gzip.compress(b"x" * 12345))
    assert compress.known_size(str(p), "gz") == 12345
    assert compress.known_size(str(tmp_path / "fehlt.gz"), "gz") is None


@zstd
def test_zstd_multi_frame(tmp_path):
    import zstandard

    p = tmp_path / "multi.zst"
    c = zstandard.ZstdCompressor()
    p.write_bytes(c.compress(b"teil1-") + c.compress(b"teil2"))
    with compress.open_read(str(p), "zst") as r:
        assert r.read() == b"teil1-teil2"


@pytest.mark.parametrize("fmt", [pytest.param(ar.TAR_ZST, marks=zstd), ar.TAR_LZMA])
def test_tar_stream_create_and_extract(tmp_path, fmt):  # L-4400/L-4401/L-4410
    src = _src(tmp_path)
    arch = tmp_path / ("x" + (".tar.zst" if fmt == ar.TAR_ZST else ".tar.lzma"))
    ar.create_archive([str(src)], str(arch), fmt, _ctx())
    assert ar.uncompressed_size(str(arch), fmt) == 15 + 5000
    dest = tmp_path / "out"
    dest.mkdir()
    ar.extract_archive(str(arch), fmt, str(dest), _ctx())
    assert (dest / "src" / "a.txt").read_text() == "Hallo Zstandard"
    assert (dest / "src" / "unter" / "b.bin").read_bytes() == (src / "unter" / "b.bin").read_bytes()
    if fmt == ar.TAR_LZMA:  # wirklich das alte .lzma-Format, kein .xz
        assert arch.read_bytes()[:6] != b"\xfd7zXZ\x00"


@zstd
def test_tzst_written_by_external_tool_style(tmp_path):
    """.tar.zst wie von „tar --zstd“ erzeugt: reines tar, darüber ein zst-Strom."""
    import zstandard

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("ordner/datei.txt")
        payload = b"inhalt"
        info.size = len(payload)
        t.addfile(info, io.BytesIO(payload))
    arch = tmp_path / "pkg.tzst"
    arch.write_bytes(zstandard.ZstdCompressor().compress(buf.getvalue()))
    from panepilot import archivefs

    idx = archivefs.read_index(str(arch))
    assert [i.name for i in idx.listdir("ordner")] == ["datei.txt"]
    dest = tmp_path / "out"
    dest.mkdir()
    archivefs.extract_items(idx, ["ordner/datei.txt"], "ordner", str(dest), _ctx())
    assert (dest / "datei.txt").read_bytes() == b"inhalt"


@pytest.mark.parametrize("kind,maker", [
    ("gz", gzip.compress), ("bz2", bz2.compress), ("xz", lzma.compress),
    ("lzma", lambda d: lzma.compress(d, format=lzma.FORMAT_ALONE)),
    pytest.param("zst", None, marks=zstd),
])
def test_single_file_browse_and_extract(tmp_path, kind, maker):  # L-4402
    from panepilot import archivefs

    data = b"%PDF-1.4 inhalt " * 1000
    if maker is None:
        import zstandard

        maker = zstandard.ZstdCompressor().compress
    arch = tmp_path / ("bericht.pdf." + kind)
    arch.write_bytes(maker(data))
    idx = archivefs.read_index(str(arch))
    items = idx.listdir("")
    assert [(i.name, i.size) for i in items] == [("bericht.pdf", len(data))]
    dest = tmp_path / "out"
    dest.mkdir()
    archivefs.extract_items(idx, ["bericht.pdf"], "", str(dest), _ctx())
    assert (dest / "bericht.pdf").read_bytes() == data
    dest2 = tmp_path / "out2"
    dest2.mkdir()
    ar.extract_archive(str(arch), kind, str(dest2), _ctx())
    assert (dest2 / "bericht.pdf").read_bytes() == data
    assert ar.uncompressed_size(str(arch), kind) > 0


def test_single_damaged(tmp_path):
    arch = tmp_path / "kaputt.txt.gz"
    arch.write_bytes(b"\x1f\x8b\x08\x00kaputt")
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(ar.ArchiveError):
        ar.extract_archive(str(arch), ar.GZ, str(dest), _ctx())
    assert not (dest / "kaputt.txt").exists()


def test_zip_containers_browse_read_only(tmp_path):  # L-4411/L-4412
    from panepilot import archivefs, archivewrite

    book = tmp_path / "buch.epub"
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("OEBPS/kapitel1.xhtml", "<html/>")
    idx = archivefs.read_index(str(book))
    assert {i.name for i in idx.listdir("")} == {"mimetype", "OEBPS"}
    assert archivewrite.writable(idx)  # nur lesen
    plain = tmp_path / "x.zip"
    shutil.copy(book, plain)
    assert archivewrite.writable(archivefs.read_index(str(plain))) is None


@zstd
def test_tar_zst_writable(tmp_path):  # L-4401: hinzufügen/löschen/umbenennen wie bei .tar.gz
    from panepilot import archivefs, archivewrite

    src = _src(tmp_path)
    arch = tmp_path / "x.tar.zst"
    ar.create_archive([str(src / "a.txt")], str(arch), ar.TAR_ZST, _ctx())
    idx = archivefs.read_index(str(arch))
    assert archivewrite.writable(idx) is None
    extra = tmp_path / "neu.txt"
    extra.write_text("neu")
    plan = archivewrite.Plan(add=[(str(extra), "neu.txt")], rename=[("a.txt", "umbenannt.txt")])
    archivewrite.apply(idx, plan)
    idx = archivefs.read_index(str(arch))
    assert sorted(i.name for i in idx.listdir("")) == ["neu.txt", "umbenannt.txt"]
    plan = archivewrite.Plan(delete=["neu.txt"])
    archivewrite.apply(archivefs.read_index(str(arch)), plan)
    assert [i.name for i in archivefs.read_index(str(arch)).listdir("")] == ["umbenannt.txt"]


def test_single_and_seven_read_only(tmp_path):
    from panepilot import archivefs, archivewrite

    arch = tmp_path / "a.txt.gz"
    arch.write_bytes(gzip.compress(b"x"))
    assert archivewrite.writable(archivefs.read_index(str(arch)))


@need_7z
def test_seven_read_formats(tmp_path):  # L-4420: über 7-Zip ansehen und entpacken (hier: .wim)
    from panepilot import archivefs, archivewrite

    src = _src(tmp_path)
    arch = tmp_path / "abbild.wim"
    res = subprocess.run([ar.seven_zip(), "a", "-twim", str(arch), str(src / "a.txt")], capture_output=True)
    if res.returncode != 0:
        pytest.skip("7-Zip kann hier kein .wim schreiben")
    idx = archivefs.read_index(str(arch))
    found = [(d + "/" + n).strip("/") for d, items in idx.dirs.items() for n, it in items.items() if not it.is_dir]
    assert any(f.endswith("a.txt") for f in found), found  # 7-Zip legt bei .wim ggf. einen Abbild-Ordner davor
    assert archivewrite.writable(idx)
    inner = next(f for f in found if f.endswith("a.txt"))
    dest = tmp_path / "out"
    dest.mkdir()
    archivefs.extract_items(idx, [inner], "", str(dest), _ctx())
    assert any(p.name == "a.txt" for p in dest.rglob("*"))
    dest2 = tmp_path / "out2"
    dest2.mkdir()
    ar.extract_archive(str(arch), "wim", str(dest2), _ctx())
    assert any(p.name == "a.txt" for p in dest2.rglob("*"))


def test_container_not_opened_by_double_click(qapp, tmp_path, monkeypatch):  # L-4412/L-4421
    from panepilot.mainwindow import MainWindow

    book = tmp_path / "buch.epub"
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
    plain = tmp_path / "x.zip"
    shutil.copy(book, plain)
    w = MainWindow()
    try:
        panel = w.sides["left"].panel
        panel.navigate(str(tmp_path))
        opened = []
        panel.open_file_requested.disconnect()  # kein echtes Standardprogramm starten
        panel.open_file_requested.connect(opened.append)
        entry = next(e for e in panel.model.entries() if e.name == "buch.epub")
        panel.open_entry(entry)
        assert opened == [str(book)] and not panel.in_archive  # Standardprogramm (E-Book-Leser)
        assert panel.can_open_archive(entry)  # „Als Archiv öffnen“ geht
        panel.navigate(str(tmp_path))
        entry = next(e for e in panel.model.entries() if e.name == "x.zip")
        panel.open_entry(entry)
        assert panel.in_archive
    finally:
        w._skip_save_state = True
        w.close()


def test_column_profile_per_side_survives_restart(qapp):  # Fehler seit 1.0: rechts fiel auf „Links“ zurück
    from panepilot import colprofiles as cp
    from panepilot.config import STATE_FILE, config_dir
    from panepilot.mainwindow import MainWindow

    w = MainWindow()
    left, right = w.sides["left"].panel, w.sides["right"].panel
    left.view.header().resizeSection(0, 333)
    cp.save("Links", left.profile_data())
    right.view.header().resizeSection(0, 151)
    cp.save("Rechts", right.profile_data())
    for name in cp.names():
        if name not in ("Links", "Rechts"):
            os.remove(os.path.join(config_dir(), cp.SUBDIR, name + ".json"))
    w.set_column_profile("left", "Links")
    w.set_column_profile("right", "Rechts")
    w.close()
    state = json.load(open(os.path.join(config_dir(), STATE_FILE), encoding="utf-8"))
    assert state["sides"]["right"]["column_profile"] == "Rechts"
    w2 = MainWindow()
    try:
        assert w2.sides["left"].panel.column_profile == "Links"
        assert w2.sides["right"].panel.column_profile == "Rechts"
        assert w2.sides["right"].panel.view.header().sectionSize(0) == 151
    finally:
        w2._skip_save_state = True
        w2.close()


def test_run_tool_reads_output_without_selectors(tmp_path):
    """Fortschritt externer Packprogramme ohne „selectors“ (Windows-tauglich)."""
    import sys

    script = tmp_path / "p.py"
    script.write_text("import sys,time\nfor p in (10,50,100):\n    print(f'{p}%', flush=True)\n    time.sleep(0.05)\n")
    got = []
    ctx = _ctx(lambda n, name: got.append(n))
    ar._run_tool([sys.executable, str(script)], str(tmp_path), 1000, "p", ctx)
    assert sum(got) == 1000


def test_7z_list_windows_line_endings():
    """7-Zip unter Windows gibt CRLF aus – vorher blieb jede Archivliste leer."""
    from panepilot import archivefs

    text = ("7-Zip 24.08\r\n\r\n--\r\nPath = x.7z\r\nType = 7z\r\n\r\n----------\r\n"
            "Path = ordner\\a.txt\r\nSize = 5\r\nFolder = -\r\nModified = 2026-12-05 10:00:00\r\n\r\n"
            "Path = ordner\r\nFolder = +\r\n\r\n")
    entries = archivefs.parse_7z_list(text)
    assert [e["Path"] for e in entries] == ["ordner\\a.txt", "ordner"]
    assert entries[0]["Size"] == "5"
