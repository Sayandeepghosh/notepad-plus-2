"""Side-by-side comparison of two texts."""

from __future__ import annotations

import difflib

from PyQt6.Qsci import QsciScintilla
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QSplitter,
                             QVBoxLayout, QWidget)

from . import theme

SAME, REMOVED, ADDED, CHANGED = "same", "removed", "added", "changed"
_FILLER, _REMOVED, _ADDED, _CHANGED = 8, 9, 10, 11   # marker numbers


def align(left: list[str], right: list[str]) -> list[tuple[str, int | None, int | None]]:
    """Rows of (kind, left line, right line); None where a side has no line."""
    large = max(len(left), len(right)) > 20_000
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=large)
    rows: list[tuple[str, int | None, int | None]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            rows += [(SAME, i, j) for i, j in zip(range(i1, i2), range(j1, j2))]
            continue
        kind = {"delete": REMOVED, "insert": ADDED, "replace": CHANGED}[tag]
        for offset in range(max(i2 - i1, j2 - j1)):
            i = i1 + offset if i1 + offset < i2 else None
            j = j1 + offset if j1 + offset < j2 else None
            rows.append((kind, i, j))
    return rows


def split_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


class _Side(QsciScintilla):
    def __init__(self, dark: bool) -> None:
        super().__init__()
        palette = theme.colors(dark)
        font = theme.editor_font(10)
        self.setUtf8(True)
        self.setFont(font)
        self.setColor(QColor(palette["text"]))
        self.setPaper(QColor(palette["base"]))
        default = QsciScintilla.STYLE_DEFAULT
        send = self.SendScintilla
        send(QsciScintilla.SCI_STYLESETFORE, default, QColor(palette["text"]))
        send(QsciScintilla.SCI_STYLESETBACK, default, QColor(palette["base"]))
        send(QsciScintilla.SCI_STYLESETFONT, default, font.family().encode("utf-8"))
        send(QsciScintilla.SCI_STYLESETSIZE, default, font.pointSize())
        send(QsciScintilla.SCI_STYLECLEARALL)
        self.setTabWidth(4)
        send(QsciScintilla.SCI_SETSCROLLWIDTH, 1)
        send(QsciScintilla.SCI_SETSCROLLWIDTHTRACKING, True)
        self.setCaretForegroundColor(QColor(palette["text"]))
        self.setMarginType(0, QsciScintilla.MarginType.TextMarginRightJustified)
        self.setMarginMarkerMask(0, 0)
        self.setMarginWidth(1, 0)
        self.setMarginsBackgroundColor(QColor(palette["margin"]))
        self.setMarginsForegroundColor(QColor(palette["margin_text"]))
        tints = (("#2b2b2b", "#3a2527", "#22351f", "#3d3219") if dark
                 else ("#eeeeee", "#fbdedb", "#dcf1d6", "#fdf0c8"))
        for marker, colour in zip((_FILLER, _REMOVED, _ADDED, _CHANGED), tints):
            self.markerDefine(QsciScintilla.MarkerSymbol.Background, marker)
            self.setMarkerBackgroundColor(QColor(colour), marker)

    def load(self, lines: list[str], numbers: list[int | None], markers: list[int | None]) -> None:
        self.setReadOnly(False)
        self.setText("\n".join(lines))
        for row, (number, marker) in enumerate(zip(numbers, markers)):
            if number is not None:
                label = str(number + 1).encode()
                self.SendScintilla(QsciScintilla.SCI_MARGINSETTEXT, row, label)
                self.SendScintilla(QsciScintilla.SCI_MARGINSETSTYLE, row,
                                   QsciScintilla.STYLE_LINENUMBER)
            if marker is not None:
                self.markerAdd(row, marker)
        self.setMarginWidth(0, "0" * (len(str(len(lines))) + 2))
        self.setReadOnly(True)


class DiffWindow(QDialog):
    def __init__(self, parent, title: str, left_name: str, left: str,
                 right_name: str, right: str, dark: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1100, 700)
        self.left, self.right = _Side(dark), _Side(dark)

        a, b = split_lines(left), split_lines(right)
        rows = align(a, b)
        left_marks = {SAME: None, REMOVED: _REMOVED, CHANGED: _CHANGED, ADDED: _FILLER}
        right_marks = {SAME: None, ADDED: _ADDED, CHANGED: _CHANGED, REMOVED: _FILLER}
        self.left.load([a[i] if i is not None else "" for _, i, _ in rows],
                       [i for _, i, _ in rows],
                       [left_marks[k] if i is not None else _FILLER for k, i, _ in rows])
        self.right.load([b[j] if j is not None else "" for _, _, j in rows],
                        [j for _, _, j in rows],
                        [right_marks[k] if j is not None else _FILLER for k, _, j in rows])
        # First row of each block of differences.
        self.changes = [n for n, row in enumerate(rows)
                        if row[0] != SAME and (n == 0 or rows[n - 1][0] == SAME)]
        self._current = -1

        for source, target in ((self.left, self.right), (self.right, self.left)):
            source.verticalScrollBar().valueChanged.connect(target.verticalScrollBar().setValue)
            source.horizontalScrollBar().valueChanged.connect(
                target.horizontalScrollBar().setValue)

        splitter = QSplitter()
        for name, side in ((left_name, self.left), (right_name, self.right)):
            box = QWidget()
            column = QVBoxLayout(box)
            column.setContentsMargins(0, 0, 0, 0)
            heading = QLabel(name)
            heading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            column.addWidget(heading)
            column.addWidget(side, 1)
            splitter.addWidget(box)

        count = len(self.changes)
        self.summary = QLabel("No differences in the text." if not count
                              else f"{count} difference{'s' if count != 1 else ''}")
        self.buttons = QHBoxLayout()
        self.buttons.addWidget(self.summary, 1)
        for label, key, step in (("Previous (Shift+F7)", "Shift+F7", -1),
                                 ("Next (F7)", "F7", 1)):
            button = QPushButton(label, enabled=bool(count), autoDefault=False)
            button.clicked.connect(lambda _=False, s=step: self.jump(s))
            QShortcut(QKeySequence(key), self, activated=lambda s=step: self.jump(s))
            self.buttons.addWidget(button)

        layout = QVBoxLayout(self)
        layout.addWidget(splitter, 1)
        layout.addLayout(self.buttons)
        if count:
            self.jump(1)

    def add_button(self, label: str, slot) -> QPushButton:
        button = QPushButton(label, autoDefault=False)
        button.clicked.connect(slot)
        self.buttons.addWidget(button)
        return button

    def jump(self, step: int) -> None:
        if not self.changes:
            return
        self._current = (self._current + step) % len(self.changes)
        row = self.changes[self._current]
        self.left.setFirstVisibleLine(max(0, row - 5))
        self.right.setCursorPosition(row, 0)
        self.right.setFirstVisibleLine(max(0, row - 5))
