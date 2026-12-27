"""Reading and writing text files without losing bytes."""

from __future__ import annotations

import codecs
import hashlib
import os

from PyQt6.QtCore import QIODevice, QSaveFile

# key -> (label shown to the user, Python codec, byte order mark written on save)
ENCODINGS: dict[str, tuple[str, str, bytes]] = {
    "utf-8": ("UTF-8", "utf-8", b""),
    "utf-8-bom": ("UTF-8-BOM", "utf-8", codecs.BOM_UTF8),
    "utf-16-le": ("UTF-16 LE BOM", "utf-16-le", codecs.BOM_UTF16_LE),
    "utf-16-be": ("UTF-16 BE BOM", "utf-16-be", codecs.BOM_UTF16_BE),
    "cp1252": ("ANSI (Windows-1252)", "cp1252", b""),
    "latin-1": ("ISO 8859-1", "latin-1", b""),
}

MAX_FILE_BYTES = 512 * 1024 * 1024


class BinaryFileError(ValueError):
    """The file holds NUL characters, which the editor cannot keep intact."""


def decode(data: bytes, forced: str | None = None) -> tuple[str, str]:
    """Return (text, encoding key). Detects the encoding unless one is forced."""
    if forced is None:
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            raise BinaryFileError("UTF-32 files are not supported.")
        if data.startswith(codecs.BOM_UTF8):
            forced = "utf-8-bom"
        elif data.startswith(codecs.BOM_UTF16_LE):
            forced = "utf-16-le"
        elif data.startswith(codecs.BOM_UTF16_BE):
            forced = "utf-16-be"

    if forced is not None:
        _, codec, bom = ENCODINGS[forced]
        if bom and data.startswith(bom):
            data = data[len(bom):]
        return _checked(data.decode(codec)), forced

    if b"\x00" in data:
        raise BinaryFileError("This looks like a binary file.")
    for key in ("utf-8", "cp1252"):
        try:
            return _checked(data.decode(ENCODINGS[key][1])), key
        except UnicodeDecodeError:
            continue
    # Latin-1 maps every byte to a character, so it always round-trips.
    return _checked(data.decode("latin-1")), "latin-1"


def _checked(text: str) -> str:
    if "\x00" in text:
        raise BinaryFileError("This looks like a binary file.")
    return text


def encode(text: str, encoding: str) -> bytes:
    """Encode for saving. Raises UnicodeEncodeError rather than replacing characters."""
    _, codec, bom = ENCODINGS[encoding]
    return bom + text.encode(codec)


def detect_eol(text: str) -> tuple[str, bool]:
    """Return (dominant line ending, whether the file mixes several)."""
    crlf = text.count("\r\n")
    counts = {
        "CRLF": crlf,
        "LF": text.count("\n") - crlf,
        "CR": text.count("\r") - crlf,
    }
    used = [name for name, count in counts.items() if count]
    if not used:
        return "CRLF", False
    return max(used, key=counts.__getitem__), len(used) > 1


def detect_indent(text: str) -> tuple[bool, int]:
    """Return (use tabs, width), judged from the first 2000 lines."""
    tabs = 0
    widths: list[int] = []
    for line in text[:200_000].splitlines()[:2000]:
        if line.startswith("\t"):
            tabs += 1
        elif line.startswith("  "):
            width = len(line) - len(line.lstrip(" "))
            if line.strip() and not line.lstrip().startswith("*"):
                widths.append(width)
    if tabs > len(widths):
        return True, 4
    if not widths:
        return False, 4
    return False, 2 if min(widths) == 2 else 4


def digest(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def stamp(path: str) -> list[int] | None:
    """Cheap fingerprint used to notice changes made by other programs."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return [info.st_mtime_ns, info.st_size]


def read_bytes(path: str) -> bytes:
    if os.path.getsize(path) > MAX_FILE_BYTES:
        raise OSError("Files over 512 MB are not supported yet.")
    with open(path, "rb") as handle:
        return handle.read()


def write_atomic(path: str, data: bytes) -> None:
    """Replace the file in one step, so a failed save leaves the old file intact."""
    target = QSaveFile(path)
    if not target.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(target.errorString())
    if target.write(data) != len(data):
        target.cancelWriting()
        raise OSError(target.errorString())
    if not target.commit():
        raise OSError(target.errorString())
