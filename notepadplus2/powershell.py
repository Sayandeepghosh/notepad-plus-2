"""PowerShell highlighting. QScintilla has no built-in lexer for it."""

from __future__ import annotations

import re

from PyQt6.Qsci import QsciLexerCustom, QsciScintilla

DEFAULT, COMMENT, BLOCK, STRING, HERE, VARIABLE, KEYWORD, CMDLET, NUMBER, OPERATOR = range(10)

_NAMES = ("Default", "Comment", "Block comment", "String", "Here string", "Variable",
          "Keyword", "Cmdlet function", "Number", "Operator")

_TOKEN = re.compile(rb"""
    (?P<block><\#.*?(?:\#>|\Z))
  | (?P<here>@(?P<q>["'])[ \t]*\r?\n.*?(?:\r?\n(?P=q)@|\Z))
  | (?P<comment>\#[^\r\n]*)
  | (?P<string>"(?:`.|""|[^"`\r\n])*"?|'(?:''|[^'\r\n])*'?)
  | (?P<variable>\$(?:\{[^}\r\n]*\}|[\w:?^$]+))
  | (?P<keyword>(?i:(?<![\w-])(?:begin|break|catch|class|continue|data|do|dynamicparam|else|
        elseif|end|enum|exit|filter|finally|for|foreach|from|function|if|in|param|process|
        return|switch|throw|trap|try|until|using|while)(?![\w-])))
  | (?P<cmdlet>[A-Za-z]+-[A-Za-z][A-Za-z0-9]*)
  | (?P<number>(?<![\w.])(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)(?:[kKmMgGtT][bB])?(?![\w.]))
  | (?P<operator>[{}()\[\]|;,=+*/<>!&%.-])
""", re.VERBOSE | re.DOTALL)

_STYLES = {"block": BLOCK, "here": HERE, "comment": COMMENT, "string": STRING,
           "variable": VARIABLE, "keyword": KEYWORD, "cmdlet": CMDLET,
           "number": NUMBER, "operator": OPERATOR}


class PowerShellLexer(QsciLexerCustom):
    def language(self) -> str:
        return "PowerShell"

    def description(self, style: int) -> str:
        return _NAMES[style] if 0 <= style < len(_NAMES) else ""

    def styleText(self, start: int, end: int) -> None:
        editor = self.editor()
        if editor is None:
            return
        data = editor.text().encode("utf-8")
        send = editor.SendScintilla

        def style_at(position: int) -> int:
            return send(QsciScintilla.SCI_GETSTYLEAT, position) & 0xFF

        restart = data.rfind(b"\n", 0, start) + 1
        # A multi-line token must be read again from where it began.
        while restart > 0 and style_at(restart - 1) in (BLOCK, HERE):
            previous = restart - 1
            while previous > 0 and style_at(previous - 1) in (BLOCK, HERE):
                previous -= 1
            restart = data.rfind(b"\n", 0, previous) + 1
        newline = data.find(b"\n", end)
        end = len(data) if newline < 0 else newline + 1

        self.startStyling(restart)
        position = restart
        for token in _TOKEN.finditer(data, restart):
            if token.start() >= end:
                break
            if token.start() > position:
                self.setStyling(token.start() - position, DEFAULT)
            self.setStyling(token.end() - token.start(), _STYLES[token.lastgroup])
            position = token.end()
        if position < end:
            self.setStyling(end - position, DEFAULT)
