"""Pattern-based symbol listing for the Function List panel."""

from __future__ import annotations

import re

_NOT_NAMES = {"if", "for", "while", "switch", "catch", "return", "else", "new",
              "function", "sizeof", "using", "lock", "foreach", "elif", "with"}

_C_LIKE = [
    r"^[ \t]*(?:class|struct|interface|enum|namespace|record)\s+(\w+)",
    r"^[ \t]*(?:[\w:<>\[\],~*&]+[ \t*&]+)+((?:\w+::)*~?\w+)[ \t]*\([^;{}]*\)[^;{}()]*(?:\{|$)",
    r"^[ \t]*(?:public|private|protected|internal)[^=;(\n]*\bclass\s+(\w+)",
]

_JAVASCRIPT = [
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)",
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)",
    r"^[ \t]*(?:export\s+)?(?:interface|type|enum)\s+(\w+)",
    r"^[ \t]*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)\n]*\)|\w+)\s*(?::[^=\n]+)?=>",
    r"^[ \t]+(?:(?:static|async|public|private|protected|get|set)\s+)*(\w+)\s*\([^)\n]*\)\s*(?::[^{\n]+)?\{",
]

_PATTERNS: dict[str, list[str]] = {
    "Python": [r"^[ \t]*(?:async\s+)?def\s+(\w+)", r"^[ \t]*class\s+(\w+)"],
    "JavaScript": _JAVASCRIPT,
    "TypeScript": _JAVASCRIPT,
    "C": _C_LIKE,
    "C++": _C_LIKE,
    "C#": _C_LIKE,
    "Java": _C_LIKE,
    "Go": [r"^func\s+(?:\([^)]*\)\s*)?(\w+)", r"^type\s+(\w+)"],
    "Rust": [r"^[ \t]*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|mod)\s+(\w+)",
             r"^[ \t]*impl(?:<[^>]*>)?\s+([\w:]+)"],
    "Ruby": [r"^[ \t]*(?:def|class|module)\s+([\w.?!]+)"],
    "Lua": [r"^[ \t]*(?:local\s+)?function\s+([\w.:]+)"],
    "Perl": [r"^[ \t]*sub\s+(\w+)"],
    "PowerShell": [r"^[ \t]*(?:function|filter|class)\s+([\w:-]+)"],
    "Shell": [r"^[ \t]*(?:function\s+)?([\w-]+)\s*\(\)", r"^[ \t]*function\s+([\w-]+)"],
    "Batch": [r"^:(\w+)"],
    "Markdown": [r"^(#{1,6}[ \t]+.+?)[ \t]*$"],
    "INI": [r"^\[([^\]\n]+)\]"],
    "TOML": [r"^\[{1,2}([^\]\n]+)\]"],
    "SQL": [r"(?i)^[ \t]*create\s+(?:or\s+replace\s+)?(?:table|view|procedure|function|trigger|index)\s+(?:if\s+not\s+exists\s+)?([\w.\[\]\"]+)"],
}


def find_symbols(language: str, text: str) -> list[tuple[str, int]]:
    """Return (name, zero-based line) pairs in file order."""
    patterns = _PATTERNS.get(language)
    if not patterns:
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    found: dict[int, str] = {}
    for source in patterns:
        flags = re.MULTILINE
        if source.startswith("(?i)"):
            source, flags = source[4:], flags | re.IGNORECASE
        for match in re.finditer(source, text, flags):
            name = match.group(1)
            if name not in _NOT_NAMES:
                found.setdefault(match.start(1), name)

    symbols: list[tuple[str, int]] = []
    line, previous = 0, 0
    for position in sorted(found):
        line += text.count("\n", previous, position)
        previous = position
        symbols.append((found[position], line))
    return symbols
