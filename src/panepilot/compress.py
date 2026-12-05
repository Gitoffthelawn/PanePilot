"""Einfache Komprimierungen als Datenströme (v3.4.0, L-4400 ff.).

gzip, bzip2, xz und lzma bringt Python mit. Zstandard (.zst) kommt aus der mitgelieferten Bibliothek
``zstandard`` (ab Python 3.14 auch aus ``compression.zstd``). Alle Funktionen liefern Dateiobjekte im
Binärmodus; Schließen schließt auch die zugrunde liegende Datei.
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import os

GZ, BZ2, XZ, LZMA, ZST = "gz", "bz2", "xz", "lzma", "zst"
KINDS = (GZ, BZ2, XZ, LZMA, ZST)


def _zstd():
    """('std', modul) für compression.zstd, ('zstandard', modul) oder None."""
    try:
        from compression import zstd  # type: ignore[import-not-found]  # Python ≥ 3.14

        return "std", zstd
    except ImportError:
        pass
    try:
        import zstandard  # type: ignore[import-not-found]

        return "zstandard", zstandard
    except ImportError:
        return None


def available(kind: str) -> bool:
    return kind in KINDS and (kind != ZST or _zstd() is not None)


def _raw(source, mode: str):
    return open(source, mode) if isinstance(source, (str, os.PathLike)) else source  # noqa: SIM115


def open_read(source, kind: str):
    """Entpackender Lesestrom (source = Pfad oder Binär-Dateiobjekt)."""
    if kind == GZ:
        return gzip.open(source, "rb")
    if kind == BZ2:
        return bz2.BZ2File(source, "rb")
    if kind in (XZ, LZMA):
        return lzma.LZMAFile(source, "rb", format=lzma.FORMAT_AUTO)
    if kind == ZST:
        mod = _zstd()
        if mod is None:
            raise OSError("zstandard")
        if mod[0] == "std":
            return mod[1].ZstdFile(source, "rb")
        return _ZstdReader(mod[1], _raw(source, "rb"))
    raise ValueError(kind)


def open_write(target, kind: str, exclusive: bool = False):
    """Packender Schreibstrom; erst close() schreibt das Ende des Datenstroms."""
    mode = "xb" if exclusive else "wb"
    raw = _raw(target, mode)
    if kind == GZ:
        return _Closing(gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=6), raw)
    if kind == BZ2:
        return _Closing(bz2.BZ2File(raw, "wb"), raw)
    if kind == XZ:
        return _Closing(lzma.LZMAFile(raw, "wb", format=lzma.FORMAT_XZ), raw)
    if kind == LZMA:
        return _Closing(lzma.LZMAFile(raw, "wb", format=lzma.FORMAT_ALONE), raw)
    if kind == ZST:
        mod = _zstd()
        if mod is None:
            raw.close()
            raise OSError("zstandard")
        if mod[0] == "std":
            return _Closing(mod[1].ZstdFile(raw, "wb", level=9), raw)
        return mod[1].ZstdCompressor(level=9).stream_writer(raw, closefd=True)
    raw.close()
    raise ValueError(kind)


class _Closing:
    """Schließt erst den Packstrom, dann die Datei darunter."""

    def __init__(self, stream, raw) -> None:
        self._stream, self._raw = stream, raw

    def write(self, data) -> int:
        return self._stream.write(data)

    def flush(self) -> None:
        self._stream.flush()

    def close(self) -> None:
        try:
            self._stream.close()
        finally:
            self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class _ZstdReader:
    """zstandard-Lesestrom über alle Frames (auch von pzstd/zstd -T erzeugte Dateien)."""

    def __init__(self, mod, raw) -> None:
        self._raw = raw
        self._reader = mod.ZstdDecompressor().stream_reader(raw, read_across_frames=True, closefd=False)

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            chunks = []
            while True:
                part = self._reader.read(1 << 20)
                if not part:
                    return b"".join(chunks)
                chunks.append(part)
        return self._reader.read(size)

    def readable(self) -> bool:
        return True

    def close(self) -> None:
        try:
            self._reader.close()
        finally:
            self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def known_size(path: str, kind: str) -> int | None:
    """Entpackte Größe, wenn sie ohne Entpacken bekannt ist (gzip: letzte 4 Byte, zst: Frame-Kopf)."""
    try:
        if kind == GZ:
            with open(path, "rb") as fh:
                fh.seek(-4, os.SEEK_END)
                return int.from_bytes(fh.read(4), "little")
        if kind == ZST:
            mod = _zstd()
            if mod is not None and mod[0] == "zstandard":
                with open(path, "rb") as fh:
                    head = fh.read(18)
                size = mod[1].frame_content_size(head)
                return size if size is not None and size >= 0 else None
    except (OSError, ValueError, Exception):  # noqa: BLE001 – beschädigte Köpfe: unbekannt
        return None
    return None
