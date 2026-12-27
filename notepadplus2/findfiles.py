"""Searching a folder tree, without touching the editor or the screen."""

from __future__ import annotations

import fnmatch
import os
import re
import stat
from dataclasses import dataclass

from . import searching, textio

MAX_SEARCH_BYTES = 20 * 1024 * 1024
MAX_MATCHES = 10_000


@dataclass
class FileHits:
    path: str
    text: str                  # the content the match positions refer to
    encoding: str
    digest: str | None         # None when the text came from an open tab
    matches: list[searching.Match]


@dataclass
class Summary:
    searched: int = 0
    skipped: int = 0           # binary, too large or unreadable
    matches: int = 0
    truncated: bool = False
    cancelled: bool = False


def parse_filters(text: str) -> list[str]:
    parts = [part for part in re.split(r"[;,\s]+", text) if part]
    # "*.*" means every file, including names without a dot, as on Windows.
    return ["*" if part == "*.*" else part for part in parts] or ["*"]


def _hidden(entry_path: str, name: str) -> bool:
    if name.startswith("."):
        return True
    try:
        attributes = getattr(os.lstat(entry_path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))


def iter_files(root: str, filters: list[str], recursive: bool, hidden: bool):
    for folder, folders, files in os.walk(root):   # does not follow linked folders
        if not recursive:
            folders[:] = []
        elif not hidden:
            folders[:] = [f for f in folders if not _hidden(os.path.join(folder, f), f)]
        folders.sort(key=str.lower)
        for name in sorted(files, key=str.lower):
            path = os.path.join(folder, name)
            if not any(fnmatch.fnmatch(name, pattern) for pattern in filters):
                continue
            # A linked file may point outside the chosen folder; replacing would follow it.
            if os.path.islink(path) or (not hidden and _hidden(path, name)):
                continue
            yield path


def search(root: str, filters: list[str], recursive: bool, hidden: bool, pattern: re.Pattern,
           open_texts: dict[str, tuple[str, str]],
           cancelled=lambda: False) -> tuple[list[FileHits], Summary]:
    """open_texts maps a normalised path to (text, encoding) for documents in tabs."""
    results: list[FileHits] = []
    summary = Summary()
    for path in iter_files(root, filters, recursive, hidden):
        if cancelled():
            summary.cancelled = True
            break
        opened = open_texts.get(os.path.normcase(os.path.realpath(path)))
        try:
            if opened:
                (text, encoding), fingerprint = opened, None
            else:
                if os.path.getsize(path) > MAX_SEARCH_BYTES:
                    summary.skipped += 1
                    continue
                data = textio.read_bytes(path)
                text, encoding = textio.decode(data)
                fingerprint = textio.digest(data)
        except (OSError, ValueError):
            summary.skipped += 1
            continue
        summary.searched += 1
        matches = searching.find_all(pattern, text)
        if not matches:
            continue
        room = MAX_MATCHES - summary.matches
        if len(matches) > room:
            matches, summary.truncated = matches[:room], True
        summary.matches += len(matches)
        results.append(FileHits(path, text, encoding, fingerprint, matches))
        if summary.matches >= MAX_MATCHES:
            summary.truncated = True
            break
    return results, summary


def edits_for(hits: FileHits, chosen: list[searching.Match], template: str,
              mode: str) -> list[tuple[int, int, str]]:
    eol = {"CRLF": "\r\n", "LF": "\n", "CR": "\r"}[textio.detect_eol(hits.text)[0]]
    return [(m.start, m.end, searching.replacement(m, template, mode, eol)) for m in chosen]


def apply_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    pieces, position = [], 0
    for start, end, new in edits:
        pieces += (text[position:start], new)
        position = end
    pieces.append(text[position:])
    return "".join(pieces)
