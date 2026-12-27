"""Side panels: Function List and Document Map."""

from __future__ import annotations

import re

from PyQt6.Qsci import QsciScintilla
from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from . import theme
from .editor import Editor
from .symbols import find_symbols

SYMBOL_LIMIT_BYTES = 1024 * 1024


class FunctionList(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.editor: Editor | None = None
        self.filter = QLineEdit(placeholderText="Filter")
        self.filter.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 0)
        layout.addWidget(self.filter)
        layout.addWidget(self.list)
        self.timer = QTimer(self, singleShot=True, interval=400)
        self.timer.timeout.connect(self.refresh)
        self.filter.textChanged.connect(self._apply_filter)
        self.list.itemActivated.connect(self._jump)
        self.list.itemClicked.connect(self._jump)

    def set_editor(self, editor: Editor | None) -> None:
        self.editor = editor
        self.refresh()

    def schedule(self) -> None:
        self.timer.start()

    def refresh(self) -> None:
        self.list.clear()
        if self.editor is None or not self.isVisible():
            return
        if self.editor.length_bytes() > SYMBOL_LIMIT_BYTES:
            # Scanning after every typing pause would stall the editor.
            note = QListWidgetItem("Off for files over 1 MB")
            note.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(note)
            return
        for name, line in find_symbols(self.editor.language, self.editor.text()):
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, line)
            item.setToolTip(f"Line {line + 1}")
            self.list.addItem(item)
        self._apply_filter()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.schedule()

    def _apply_filter(self) -> None:
        needle = self.filter.text().lower()
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(needle not in item.text().lower())

    def _jump(self, item: QListWidgetItem) -> None:
        if self.editor is not None:
            self.editor.go_to_line(item.data(Qt.ItemDataRole.UserRole))


class DocumentMap(QWidget):
    """A miniature of the document. Click or drag to scroll."""

    LINE = 2.0     # pixels per line
    COLUMN = 0.8   # pixels per character

    def __init__(self) -> None:
        super().__init__()
        self.editor: Editor | None = None
        self.first = 0
        self.setMinimumWidth(80)

    def set_editor(self, editor: Editor | None) -> None:
        if self.editor is not None:
            try:
                self.editor.verticalScrollBar().valueChanged.disconnect(self.update)
                self.editor.textChanged.disconnect(self.update)
            except (TypeError, RuntimeError):
                pass
        self.editor = editor
        if editor is not None:
            editor.verticalScrollBar().valueChanged.connect(self.update)
            editor.textChanged.connect(self.update)
        self.update()

    def _viewport_lines(self) -> tuple[int, int]:
        send = self.editor.SendScintilla
        top = send(QsciScintilla.SCI_DOCLINEFROMVISIBLE, self.editor.firstVisibleLine())
        return top, send(QsciScintilla.SCI_LINESONSCREEN)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        editor = self.editor
        dark = editor is not None and editor.dark
        palette = theme.colors(dark)
        painter.fillRect(self.rect(), QColor(palette["base"]))
        if editor is None or editor.is_large:
            return
        send = editor.SendScintilla
        total = editor.lines()
        fits = max(1, int(self.height() / self.LINE))
        top, on_screen = self._viewport_lines()
        self.first = 0
        if total > fits:
            progress = min(1.0, top / max(1, total - on_screen))
            self.first = int(progress * (total - fits))
        last = min(total, self.first + fits)

        # Make sure Scintilla has coloured everything that is about to be drawn.
        end = send(QsciScintilla.SCI_GETLINEENDPOSITION, last - 1)
        styled = send(QsciScintilla.SCI_GETENDSTYLED)
        if styled < end:
            send(QsciScintilla.SCI_COLOURISE, styled, end)

        painter.fillRect(
            QRectF(0, (top - self.first) * self.LINE, self.width(), on_screen * self.LINE),
            QColor(250, 170, 60, 55))
        lexer = editor.lexer()
        plain = QColor(palette["muted"])
        colours: dict[int, QColor] = {}
        for row, line in enumerate(range(self.first, last)):
            data = editor.text(line)[:160].expandtabs(4).rstrip().encode("utf-8")
            if not data:
                continue
            position = send(QsciScintilla.SCI_POSITIONFROMLINE, line)
            for word in re.finditer(rb"\S+", data):
                colour = plain
                if lexer is not None:
                    style = send(QsciScintilla.SCI_GETSTYLEAT, position + word.start()) & 0xFF
                    colour = colours.get(style)
                    if colour is None:
                        colour = colours[style] = QColor(lexer.color(style))
                painter.fillRect(
                    QRectF(6 + word.start() * self.COLUMN, row * self.LINE,
                           len(word.group()) * self.COLUMN, self.LINE * 0.7), colour)

    def mousePressEvent(self, event) -> None:
        self._scroll_to(event.position().y())

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._scroll_to(event.position().y())

    def wheelEvent(self, event) -> None:
        if self.editor is not None:
            step = -3 if event.angleDelta().y() > 0 else 3
            self.editor.setFirstVisibleLine(max(0, self.editor.firstVisibleLine() + step))

    def resizeEvent(self, _event) -> None:
        self.update()

    def _scroll_to(self, y: float) -> None:
        if self.editor is None:
            return
        line = max(0, min(self.editor.lines() - 1, self.first + int(y / self.LINE)))
        visible = self.editor.SendScintilla(QsciScintilla.SCI_VISIBLEFROMDOCLINE, line)
        _, on_screen = self._viewport_lines()
        self.editor.setFirstVisibleLine(max(0, visible - on_screen // 2))
        self.update()
