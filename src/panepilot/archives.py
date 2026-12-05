"""Archive packen und entpacken (F-530 ff., F-540 ff.).

zip und tar (auch .gz/.bz2/.xz/.lzma, mit der Bibliothek zstandard auch .zst) erledigt Python selbst,
ebenso einzeln gepackte Dateien (v3.4.0). Für .7z und .rar werden
installierte Programme genutzt (7zip, rar, unrar); fehlen sie, sind die
entsprechenden Einträge in der Oberfläche ausgegraut.

Die Funktionen laufen im Hintergrund-Thread der Dateioperationen. Fortschritt
und Abbruch laufen über Rückruffunktionen.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import lzma
import tarfile
import time
import zipfile
from dataclasses import dataclass
from typing import Callable

from .i18n import t

CHUNK = 1024 * 1024

ZIP, TAR, TAR_GZ, TAR_BZ2, TAR_XZ, SEVEN_Z, RAR = "zip", "tar", "tar.gz", "tar.bz2", "tar.xz", "7z", "rar"
TAR_ZST, TAR_LZMA = "tar.zst", "tar.lzma"  # v3.4.0 (L-4400/L-4410)
# v3.4.0 (L-4402): einzelne gepackte Dateien – „bericht.pdf.zst“ enthält „bericht.pdf“
GZ, BZ2, XZ, LZMA, ZST = "gz", "bz2", "xz", "lzma", "zst"
SINGLE_FORMATS = (GZ, BZ2, XZ, LZMA, ZST)
# Reihenfolge der Auswahlliste im Dialog „Komprimieren“
CREATE_FORMATS = (ZIP, TAR, TAR_GZ, TAR_BZ2, TAR_XZ, TAR_ZST, SEVEN_Z, RAR)
FORMAT_EXT = {ZIP: ".zip", TAR: ".tar", TAR_GZ: ".tar.gz", TAR_BZ2: ".tar.bz2", TAR_XZ: ".tar.xz",
              TAR_ZST: ".tar.zst", SEVEN_Z: ".7z", RAR: ".rar"}
# v3.4.0 (L-4420): nur lesen/entpacken über 7-Zip – Formatname = Endung ohne Punkt
SEVEN_READ_FORMATS = ("iso", "deb", "rpm", "msi", "cab", "wim", "dmg", "vhd", "vhdx", "arj", "lzh", "cpio", "zipx")
# Container: Doppelklick öffnet weiter das Standardprogramm, „Als Archiv öffnen“ im Rechtsklick (L-4412/L-4421)
_ZIP_CONTAINERS = (".jar", ".apk", ".epub", ".cbz", ".xpi", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".odg")
_SEVEN_CONTAINERS = (".iso", ".deb", ".rpm", ".msi", ".cab", ".wim", ".dmg", ".vhd", ".vhdx")
_RAR_CONTAINERS = (".cbr",)
# Erkennung an der Endung (längste zuerst)
_EXT_TO_FORMAT = (
    (".tar.gz", TAR_GZ), (".tar.bz2", TAR_BZ2), (".tar.xz", TAR_XZ), (".tar.zst", TAR_ZST), (".tar.lzma", TAR_LZMA),
    (".tgz", TAR_GZ), (".tbz2", TAR_BZ2), (".tbz", TAR_BZ2), (".txz", TAR_XZ), (".tzst", TAR_ZST), (".tlz", TAR_LZMA),
    (".tar", TAR), (".zip", ZIP), (".7z", SEVEN_Z), (".rar", RAR),
    (".gz", GZ), (".bz2", BZ2), (".xz", XZ), (".lzma", LZMA), (".zst", ZST),
    *((ext, ZIP) for ext in _ZIP_CONTAINERS), *((ext, RAR) for ext in _RAR_CONTAINERS),
    *(("." + f, f) for f in SEVEN_READ_FORMATS),
)
_TAR_MODES = {TAR: "", TAR_GZ: "gz", TAR_BZ2: "bz2", TAR_XZ: "xz"}
# Tar-Varianten, die Python nicht selbst erkennt: über einen eigenen Datenstrom (v3.4.0)
_TAR_STREAMS = {TAR_ZST: "zst", TAR_LZMA: "lzma"}
TAR_FORMATS = (*_TAR_MODES, *_TAR_STREAMS)


def is_container(name: str) -> bool:
    """Datei, die eigentlich kein Archiv „ist“ (ISO, Paket, E-Book, Office …) – nicht per Doppelklick öffnen."""
    low = name.lower()
    return low.endswith(_ZIP_CONTAINERS + _SEVEN_CONTAINERS + _RAR_CONTAINERS)


def single_name(archive_name: str) -> str:
    """'bericht.pdf.zst' → 'bericht.pdf' (Inhalt einer einzeln gepackten Datei)."""
    stem = archive_stem(archive_name)
    return stem if stem and stem != archive_name else archive_name + ".out"


def open_tar_read(archive: str, fmt: str, fileobj=None) -> tarfile.TarFile:
    """Tar-Archiv zum Lesen; .tar.zst/.tar.lzma als Datenstrom (nur der Reihe nach lesbar)."""
    from . import compress

    kind = _TAR_STREAMS.get(fmt)
    if kind is None:
        return tarfile.open(archive, "r:*") if fileobj is None else tarfile.open(fileobj=fileobj, mode="r|*")
    if not compress.available(kind):
        raise ArchiveError(missing_hint(fmt, False))
    stream = compress.open_read(fileobj if fileobj is not None else archive, kind)
    tar = tarfile.open(fileobj=stream, mode="r|")
    tar.fileobj._extfileobj = False  # TarFile.close() schließt dann auch den Datenstrom
    return tar


def open_tar_write(archive: str, fmt: str, exclusive: bool = False, **kwargs) -> tarfile.TarFile:
    from . import compress

    kind = _TAR_STREAMS.get(fmt)
    if kind is None:
        comp = _TAR_MODES[fmt]
        mode = ("x" if exclusive else "w") + (":" + comp if comp else "")
        if fmt == TAR_GZ:
            kwargs.setdefault("compresslevel", 6)
        return tarfile.open(archive, mode, **kwargs)
    if not compress.available(kind):
        raise ArchiveError(missing_hint(fmt, True))
    stream = compress.open_write(archive, kind, exclusive=exclusive)
    kwargs.pop("compresslevel", None)
    tar = tarfile.open(fileobj=stream, mode="w|", **kwargs)
    tar.fileobj._extfileobj = False
    return tar


class Cancelled(Exception):
    pass


class ArchiveError(Exception):
    pass


# --- Erkennung -------------------------------------------------------------------------
def archive_format(name: str) -> str | None:
    low = name.lower()
    for ext, fmt in _EXT_TO_FORMAT:
        if low.endswith(ext) and len(low) > len(ext):
            return fmt
    return None


def archive_stem(name: str) -> str:
    """'fotos.tar.gz' → 'fotos'."""
    low = name.lower()
    for ext, _fmt in _EXT_TO_FORMAT:
        if low.endswith(ext) and len(low) > len(ext):
            return name[: -len(ext)]
    return name


# --- Zusatzprogramme -----------------------------------------------------------------
def seven_zip() -> str | None:
    from . import tools

    return tools.find("7z")  # v3.1 (L-4110): auch C:\\Program Files\\7-Zip


def rar_tool() -> str | None:
    return shutil.which("rar")


def unrar_tool() -> str | None:
    return shutil.which("unrar") or shutil.which("rar")


def _zstd_ok() -> bool:
    from . import compress

    return compress.available("zst")


def can_create(fmt: str) -> bool:
    if fmt == SEVEN_Z:
        return seven_zip() is not None
    if fmt == RAR:
        return rar_tool() is not None
    if fmt == TAR_ZST:
        return _zstd_ok()
    return fmt in FORMAT_EXT


def can_extract(fmt: str | None) -> bool:
    if fmt == SEVEN_Z or fmt in SEVEN_READ_FORMATS:
        return seven_zip() is not None
    if fmt == RAR:
        return unrar_tool() is not None or seven_zip() is not None
    if fmt in (TAR_ZST, ZST):
        return _zstd_ok()
    return fmt in FORMAT_EXT or fmt in TAR_FORMATS or fmt in SINGLE_FORMATS


def missing_hint(fmt: str, create: bool) -> str:
    """Infotext für ausgegraute Einträge: welches Paket fehlt."""
    if fmt == SEVEN_Z or fmt in SEVEN_READ_FORMATS:
        return t("archive.needs_package", package="7zip")
    if fmt in (TAR_ZST, ZST):
        return t("archive.needs_package", package="python3-zstandard")
    if fmt == RAR:
        return t("archive.needs_package", package="rar") if create else t("archive.needs_unrar")
    return ""


def unique_archive_name(directory: str, stem: str, fmt: str) -> str:
    """'Name.zip', sonst 'Name (2).zip', 'Name (3).zip' … (F-534)."""
    ext = FORMAT_EXT[fmt]
    candidate = stem + ext
    n = 2
    while os.path.lexists(os.path.join(directory, candidate)):
        candidate = f"{stem} ({n}){ext}"
        n += 1
    return candidate


def _child_env() -> dict[str, str]:
    from .util import child_environment

    env = child_environment()
    return {k: env.value(k) for k in env.keys()}


# --- Hilfen ------------------------------------------------------------------------------
@dataclass
class _Ctx:
    progress: Callable[[int, str], None]  # (Bytes seit letztem Aufruf, Name)
    is_cancelled: Callable[[], bool]
    error: Callable[[str, str], None]

    def check(self) -> None:
        if self.is_cancelled():
            raise Cancelled()


class _CountingReader:
    """Datei-Wrapper: meldet gelesene Bytes und bricht bei Bedarf ab."""

    def __init__(self, fobj, ctx: _Ctx, name: str) -> None:
        self._f = fobj
        self._ctx = ctx
        self._name = name

    def read(self, size: int = -1) -> bytes:
        self._ctx.check()
        data = self._f.read(size)
        if data:
            self._ctx.progress(len(data), self._name)
        return data


def _walk_sources(sources: list[str]):
    """Liefert (Pfad, Name im Archiv) für alle Einträge; Basis ist der jeweilige Elternordner."""
    for src in sources:
        src = src.rstrip(os.sep) or src
        base = os.path.dirname(src)
        yield src, os.path.relpath(src, base)
        if os.path.isdir(src) and not os.path.islink(src):
            for root, dirs, files in os.walk(src, onerror=lambda e: None):
                dirs.sort()
                for name in sorted(dirs) + sorted(files):
                    full = os.path.join(root, name)
                    yield full, os.path.relpath(full, base)


def total_size(sources: list[str]) -> int:
    from .fileops import tree_size

    return sum(tree_size(s) for s in sources)


# --- Packen ------------------------------------------------------------------------------
def create_archive(sources: list[str], archive: str, fmt: str, ctx: _Ctx) -> None:
    """Packt sources nach archive. Bei Abbruch/Fehler wird das unvollständige Archiv gelöscht (F-535)."""
    try:
        if fmt == ZIP:
            _create_zip(sources, archive, ctx)
        elif fmt in TAR_FORMATS:
            _create_tar(sources, archive, fmt, ctx)
        elif fmt == SEVEN_Z:
            prog = seven_zip()
            if not prog:
                raise ArchiveError(missing_hint(fmt, True))
            _create_external([prog, "a", "-t7z", "-mx=5", "-bsp1", "-bso0", "-y", archive, "--"], sources, ctx)
        elif fmt == RAR:
            prog = rar_tool()
            if not prog:
                raise ArchiveError(missing_hint(fmt, True))
            _create_external([prog, "a", "-m3", "-r", "-y", archive, "--"], sources, ctx)
        else:
            raise ArchiveError(t("archive.unknown_format"))
    except BaseException:
        try:
            if os.path.lexists(archive):
                os.unlink(archive)
        except OSError:
            pass
        raise


def _create_zip(sources: list[str], archive: str, ctx: _Ctx) -> None:
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
        for path, arcname in _walk_sources(sources):
            ctx.check()
            arcname = arcname.replace(os.sep, "/")
            try:
                if os.path.islink(path) and os.path.isdir(path):
                    ctx.error(path, t("archive.link_dir_skipped"))
                    continue
                if os.path.isdir(path):
                    zf.write(path, arcname + "/")
                    continue
                if not os.path.isfile(path):
                    continue  # Gerätedateien, Sockets …
                info = zipfile.ZipInfo.from_file(path, arcname)
                info.compress_type = zipfile.ZIP_DEFLATED
                name = os.path.basename(path)
                with open(path, "rb") as fin, zf.open(info, "w", force_zip64=True) as fout:
                    while True:
                        ctx.check()
                        chunk = fin.read(CHUNK)
                        if not chunk:
                            break
                        fout.write(chunk)
                        ctx.progress(len(chunk), name)
            except OSError as exc:
                ctx.error(path, exc.strerror or str(exc))


def _create_tar(sources: list[str], archive: str, fmt: str, ctx: _Ctx) -> None:
    with open_tar_write(archive, fmt, exclusive=True) as tar:
        for path, arcname in _walk_sources(sources):
            ctx.check()
            try:
                info = tar.gettarinfo(path, arcname)
                if info is None:
                    continue  # Sockets o. Ä.
                if info.isreg():
                    with open(path, "rb") as fin:
                        tar.addfile(info, _CountingReader(fin, ctx, os.path.basename(path)))
                else:
                    tar.addfile(info)
            except OSError as exc:
                ctx.error(path, exc.strerror or str(exc))


# --- Entpacken ---------------------------------------------------------------------------
def uncompressed_size(archive: str, fmt: str) -> int:
    """Gesamtgröße des Inhalts (für den Fortschritt); bei 7z/rar die Archivgröße."""
    try:
        if fmt == ZIP:
            with zipfile.ZipFile(archive) as zf:
                return sum(i.file_size for i in zf.infolist())
        if fmt in TAR_FORMATS:
            with open_tar_read(archive, fmt) as tar:
                return sum(m.size for m in tar if m.isreg())
        if fmt in SINGLE_FORMATS:
            from . import compress

            return compress.known_size(archive, fmt) or os.path.getsize(archive)
        return os.path.getsize(archive)
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError, ArchiveError, ValueError):
        return 0


def _safe_relpath(name: str) -> str | None:
    """Pfad im Archiv → sicherer relativer Pfad, oder None, wenn er nach außen zeigt (F-544)."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None if ".." in parts else ""
    return os.path.join(*parts)


def extract_archive(archive: str, fmt: str, dest: str, ctx: _Ctx) -> None:
    """Entpackt archive vollständig nach dest (einem leeren Hilfsordner)."""
    if fmt == ZIP:
        _extract_zip(archive, dest, ctx)
    elif fmt in TAR_FORMATS:
        _extract_tar(archive, fmt, dest, ctx)
    elif fmt in SINGLE_FORMATS:
        extract_single(archive, fmt, os.path.join(dest, single_name(os.path.basename(archive))), ctx)
    elif fmt in (SEVEN_Z, RAR) or fmt in SEVEN_READ_FORMATS:
        size = max(os.path.getsize(archive), 1)
        prog = seven_zip()
        if fmt == RAR and unrar_tool():
            cmd = [unrar_tool(), "x", "-y", "-p-", "-idc", archive, dest + os.sep]
        elif prog:
            cmd = [prog, "x", "-y", "-bsp1", "-bso0", "-o" + dest, archive]
        else:
            raise ArchiveError(missing_hint(fmt, False))
        _run_tool(cmd, os.path.dirname(archive) or ".", size, os.path.basename(archive), ctx)
        _drop_escaping_links(dest, ctx)
    else:
        raise ArchiveError(t("archive.unknown_format"))


def _write_stream(src, target: str, name: str, ctx: _Ctx) -> None:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "wb") as fout:
        while True:
            ctx.check()
            chunk = src.read(CHUNK)
            if not chunk:
                break
            fout.write(chunk)
            ctx.progress(len(chunk), name)


def _extract_zip(archive: str, dest: str, ctx: _Ctx) -> None:
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise ArchiveError(t("archive.damaged", reason=str(exc))) from exc
    with zf:
        for info in zf.infolist():
            ctx.check()
            rel = _safe_relpath(info.filename)
            if rel is None:
                ctx.error(info.filename, t("archive.outside_target"))
                continue
            if not rel:
                continue
            target = os.path.join(dest, rel)
            try:
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                if info.flag_bits & 0x1:
                    ctx.error(info.filename, t("archive.encrypted"))
                    continue
                with zf.open(info) as src:
                    _write_stream(src, target, os.path.basename(rel), ctx)
                mode = (info.external_attr >> 16) & 0o777
                if mode & 0o111:
                    os.chmod(target, 0o755)
                mtime = time.mktime(info.date_time + (0, 0, -1))
                os.utime(target, (mtime, mtime))
            except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
                ctx.error(info.filename, getattr(exc, "strerror", None) or str(exc))


def extract_single(archive: str, fmt: str, target: str, ctx: _Ctx) -> None:
    """Einzeln gepackte Datei (.gz/.bz2/.xz/.lzma/.zst) nach target entpacken (L-4402)."""
    from . import compress

    if not compress.available(fmt):
        raise ArchiveError(missing_hint(fmt, False))
    try:
        with compress.open_read(archive, fmt) as src:
            _write_stream(src, target, os.path.basename(target), ctx)
    except Cancelled:
        raise
    except (OSError, EOFError, ValueError, lzma.LZMAError) as exc:
        try:
            os.unlink(target)
        except OSError:
            pass
        raise ArchiveError(t("archive.damaged", reason=getattr(exc, "strerror", None) or str(exc))) from exc
    except Exception as exc:  # noqa: BLE001 – zstandard.ZstdError u. Ä.
        try:
            os.unlink(target)
        except OSError:
            pass
        raise ArchiveError(t("archive.damaged", reason=str(exc))) from exc
    try:
        st = os.stat(archive)
        os.utime(target, (st.st_atime, st.st_mtime))
    except OSError:
        pass


def _extract_tar(archive: str, fmt: str, dest: str, ctx: _Ctx) -> None:
    try:
        tar = open_tar_read(archive, fmt)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ArchiveError(t("archive.damaged", reason=str(exc))) from exc
    dirs = []
    with tar:
        for member in tar:
            ctx.check()
            try:
                safe = tarfile.data_filter(member, dest)  # verhindert Pfade/Verknüpfungen nach außen (F-544)
            except tarfile.FilterError:
                ctx.error(member.name, t("archive.outside_target"))
                continue
            if safe is None:
                continue
            rel = _safe_relpath(safe.name)
            if not rel:
                if rel is None:
                    ctx.error(member.name, t("archive.outside_target"))
                continue
            target = os.path.join(dest, rel)
            try:
                if safe.isreg():
                    src = tar.extractfile(member)
                    if src is None:
                        continue
                    with src:
                        _write_stream(src, target, os.path.basename(rel), ctx)
                    if safe.mode is not None:
                        os.chmod(target, safe.mode & 0o777)
                    os.utime(target, (safe.mtime, safe.mtime))
                elif safe.isdir():
                    os.makedirs(target, exist_ok=True)
                    dirs.append((target, safe))
                else:
                    tar.extract(safe, dest, set_attrs=True, filter="fully_trusted")
            except (OSError, tarfile.TarError, EOFError) as exc:
                ctx.error(member.name, getattr(exc, "strerror", None) or str(exc))
    for target, info in reversed(dirs):  # Ordnerzeiten zuletzt setzen
        try:
            if info.mode is not None:
                os.chmod(target, (info.mode & 0o777) | stat.S_IRWXU)
            os.utime(target, (info.mtime, info.mtime))
        except OSError:
            pass


def _drop_escaping_links(dest: str, ctx: _Ctx) -> None:
    """Nach dem Entpacken mit 7z/rar: Verknüpfungen, die aus dem Ziel hinaus zeigen, entfernen."""
    real_dest = os.path.realpath(dest)
    for root, dirs, files in os.walk(dest):
        for name in dirs + files:
            full = os.path.join(root, name)
            if os.path.islink(full):
                target = os.path.realpath(full)
                if target != real_dest and not target.startswith(real_dest + os.sep):
                    os.unlink(full)
                    ctx.error(os.path.relpath(full, dest), t("archive.outside_target"))


# --- Externe Programme -------------------------------------------------------------------
_PERCENT = re.compile(rb"(\d{1,3})%")


def _create_external(cmd: list[str], sources: list[str], ctx: _Ctx) -> None:
    base = os.path.dirname(sources[0].rstrip(os.sep))
    names = [os.path.relpath(s.rstrip(os.sep), base) for s in sources]
    _run_tool(cmd + names, base, total_size(sources), os.path.basename(cmd[-2]), ctx)


def _run_tool(cmd: list[str], cwd: str, size: int, label: str, ctx: _Ctx) -> None:
    """Startet ein Packprogramm; wertet Prozentangaben für den Fortschritt aus."""
    import queue
    import threading

    try:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=_child_env())
    except OSError as exc:
        raise ArchiveError(exc.strerror or str(exc)) from exc
    output = b""
    reported = 0
    # v3.4.0: Ausgabe in einem eigenen Faden lesen – „selectors“ geht unter Windows nicht mit Pipes
    chunks: queue.Queue = queue.Queue()

    def pump() -> None:
        try:
            while True:
                data = proc.stdout.read1(65536) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
                if not data:
                    break
                chunks.put(data)
        finally:
            chunks.put(None)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        while True:
            if ctx.is_cancelled():
                proc.kill()
                proc.wait()
                raise Cancelled()
            try:
                data = chunks.get(timeout=0.2)
            except queue.Empty:
                continue
            if data is None:
                break
            output = (output + data)[-8192:]
            found = _PERCENT.findall(data)
            if found:
                pct = min(100, int(found[-1]))
                done = size * pct // 100
                if done > reported:
                    ctx.progress(done - reported, label)
                    reported = done
        proc.wait()
    finally:
        reader.join(timeout=2)
        proc.stdout.close()
    if size > reported:
        ctx.progress(size - reported, label)
    if proc.returncode not in (0, 1):  # 1 = Warnungen (z. B. einzelne Dateien nicht lesbar)
        text = output.decode("utf-8", "replace").replace("\b", "")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not re.fullmatch(r"\d{1,3}%", ln.strip())]
        raise ArchiveError("\n".join(lines[-4:]) or t("archive.tool_failed", code=proc.returncode))
