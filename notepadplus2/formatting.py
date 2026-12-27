"""Validate and re-indent JSON and XML without altering their values."""

from __future__ import annotations

import json
import re
from xml.parsers import expat


class FormatError(ValueError):
    def __init__(self, message: str, line: int, column: int) -> None:
        super().__init__(message)
        self.line, self.column = line, column      # zero-based


# JSON ---------------------------------------------------------------------
_JSON_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[{}\[\],:]|[^\s{}\[\],:"]+')


def check_json(text: str) -> None:
    try:
        # Keep numbers as text: very large ones must not make validation fail.
        json.loads(text, parse_int=str, parse_float=str)
    except json.JSONDecodeError as error:
        raise FormatError(error.msg, error.lineno - 1, error.colno - 1) from None
    except RecursionError:
        raise FormatError("Nested too deeply to check.", 0, 0) from None


def format_json(text: str, indent: str = "  ", minify: bool = False) -> str:
    """Only the space between tokens changes: numbers, order and duplicates stay."""
    check_json(text)
    tokens = _JSON_TOKEN.findall(text)
    if minify:
        return "".join(tokens)
    out: list[str] = []
    depth = 0
    for index, token in enumerate(tokens):
        if token in "{[":
            depth += 1
            empty = tokens[index + 1] in "}]"
            out.append(token if empty else f"{token}\n{indent * depth}")
        elif token in "}]":
            depth -= 1
            empty = tokens[index - 1] in "{["
            out.append(token if empty else f"\n{indent * depth}{token}")
        elif token == ",":
            out.append(f",\n{indent * depth}")
        elif token == ":":
            out.append(": ")
        else:
            out.append(token)
    return "".join(out) + "\n"


# XML ----------------------------------------------------------------------
_XML_TOKEN = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>"
    r"|<!DOCTYPE(?:[^\[>]|\[.*?\])*>"
    r"|</[^>]*>|<(?:\"[^\"]*\"|'[^']*'|[^'\">])*>|[^<]+", re.DOTALL)


def check_xml(text: str) -> None:
    parser = expat.ParserCreate()
    try:
        parser.Parse(text, True)
    except expat.ExpatError as error:
        raise FormatError(expat.ErrorString(error.code), error.lineno - 1,
                          error.offset) from None


class _Node:
    def __init__(self, start: int, open_tag: str) -> None:
        self.start, self.end = start, start
        self.open_tag, self.close_tag = open_tag, ""
        self.children: list = []      # _Node or str


def format_xml(text: str, indent: str = "  ") -> str:
    """Indent elements. Anything holding text mixed with tags is left as written."""
    check_xml(text)
    root = _Node(0, "")
    stack = [root]
    for match in _XML_TOKEN.finditer(text):
        token = match.group()
        if token.startswith("</"):
            node = stack.pop()
            node.close_tag, node.end = token, match.end()
        elif (token.startswith("<") and not token.startswith(("<!", "<?"))
              and not token.endswith("/>")):
            node = _Node(match.start(), token)
            stack[-1].children.append(node)
            stack.append(node)
        else:
            stack[-1].children.append(token)

    lines: list[str] = []

    def emit(item, depth: int) -> None:
        pad = indent * depth
        if isinstance(item, str):
            if item.strip():
                lines.append(pad + item.strip())
            return
        kids = [k for k in item.children if not (isinstance(k, str) and not k.strip())]
        texts = [k for k in kids if isinstance(k, str) and not k.startswith("<")]
        if 'xml:space="preserve"' in item.open_tag or (texts and len(item.children) > 1):
            lines.append(pad + text[item.start:item.end])
        elif texts:
            lines.append(pad + item.open_tag + texts[0] + item.close_tag)
        elif not kids:
            lines.append(pad + item.open_tag + "".join(item.children) + item.close_tag)
        else:
            lines.append(pad + item.open_tag)
            for kid in kids:
                emit(kid, depth + 1)
            lines.append(pad + item.close_tag)

    for child in root.children:
        emit(child, 0)
    return "\n".join(lines) + "\n"
