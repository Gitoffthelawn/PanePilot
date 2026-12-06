"""Kleine Hilfen für Pfade, die ohne schwere Module auskommen (v3.4.1)."""

SCHEMES = ("ftp://", "ftps://", "sftp://")


def is_remote_uri(text: str) -> bool:
    return isinstance(text, str) and text.startswith(SCHEMES)
