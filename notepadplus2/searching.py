"""Find and replace over plain strings, independent of the editor widget.

Matching runs on a copy of the text with every line ending turned into "\\n",
so that "." and "$" behave the same in Windows and Unix files. Match positions
are mapped back to the original text.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass

NORMAL, EXTENDED, REGEX = "normal", "extended", "regex"

_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "0": "\0"}
_TEMPLATE = re.compile(r"\$\$|\$(\d+)|\$\{(\w+)\}|\\(\d)|\\(.)", re.DOTALL)


@dataclass(frozen=True)
class Match:
    start: int
    end: int
    found: re.Match


def _to_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _unescape(text: str) -> str:
    return re.sub(r"\\([nrt\\])", lambda m: _ESCAPES[m.group(1)], text)


def build_pattern(term: str, mode: str, match_case: bool, whole_word: bool) -> re.Pattern:
    """Raises re.error for an invalid regular expression."""
    if mode == REGEX:
        source = term
    else:
        source = re.escape(_to_lf(_unescape(term) if mode == EXTENDED else term))
    if whole_word:
        source = rf"(?<!\w)(?:{source})(?!\w)"
    flags = re.MULTILINE if match_case else re.MULTILINE | re.IGNORECASE
    return re.compile(source, flags)


def find_all(pattern: re.Pattern, text: str) -> list[Match]:
    # Positions, in the normalised text, of newlines that were "\r\n".
    pairs = [m.start() - i for i, m in enumerate(re.finditer("\r\n", text))]
    normalised = _to_lf(text)
    return [
        Match(
            found.start() + bisect_left(pairs, found.start()),
            found.end() + bisect_left(pairs, found.end()),
            found,
        )
        for found in pattern.finditer(normalised)
    ]


def replacement(match: Match, template: str, mode: str, eol: str) -> str:
    """Text to insert for one match. Regex mode accepts $1, ${name} and \\1."""
    if mode == REGEX:
        def expand(part: re.Match) -> str:
            dollar, braced, slash, escaped = part.groups()
            if part.group(0) == "$$":
                return "$"
            group = dollar or braced or slash
            if group is not None:
                key = int(group) if group.isdigit() else group
                return match.found.group(key) or ""
            return _ESCAPES.get(escaped, "\\" + escaped)

        result = _TEMPLATE.sub(expand, template)
    elif mode == EXTENDED:
        result = _unescape(template)
    else:
        result = template
    return _to_lf(result).replace("\n", eol)


def next_match(matches: list[Match], sel_start: int, sel_end: int,
               backwards: bool, wrap: bool) -> Match | None:
    """The match after (or before) the current selection."""
    def is_current(match: Match) -> bool:
        return match.start == sel_start and match.end == sel_end

    if backwards:
        for match in reversed(matches):
            if match.end <= sel_start and not is_current(match):
                return match
        return matches[-1] if wrap and matches else None
    for match in matches:
        if match.start >= sel_end and not is_current(match):
            return match
    return matches[0] if wrap and matches else None
