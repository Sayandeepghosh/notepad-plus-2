"""Log viewer: follows a growing file and shows only the lines that match."""

from __future__ import annotations

import codecs
import os
import re
from collections import deque

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from . import theme

MAX_LINES = 50_000
TAIL_BYTES = 4 * 1024 * 1024

LEVELS = ("Error", "Warning", "Info", "Debug", "Other")
_LEVEL = re.compile(r"\b(FATAL|CRITICAL|SEVERE|ERROR|ERR|WARNING|WARN|INFO|NOTICE|DEBUG|TRACE)\b",
                    re.IGNORECASE)
_NAMES = {"fatal": "Error", "critical": "Error", "severe": "Error", "error": "Error",
          "err": "Error", "warning": "Warning", "warn": "Warning", "info": "Info",
          "notice": "Info", "debug": "Debug", "trace": "Debug"}


class LogReader:
    """Reads what has been appended since last time, surviving truncation and rotation."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.position = 0
        self.identity = None
        self.decoder = None
        self.partial = ""
        self.level = "Other"

    def poll(self) -> tuple[bool, list[tuple[str, str]]]:
        """Return (file was restarted, [(level, line)]). Raises OSError."""
        info = os.stat(self.path)
        identity = (info.st_dev, info.st_ino)
        restarted = self.identity is not None and (identity != self.identity
                                                   or info.st_size < self.position)
        first = self.identity is None or restarted
        self.identity = identity
        if first:
            with open(self.path, "rb") as handle:
                head = handle.read(4)
            encoding = "utf-8-sig"
            if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
                encoding = "utf-16"
            self.decoder = codecs.getincrementaldecoder(encoding)("replace")
            self.position, self.partial, self.level = 0, "", "Other"
        if info.st_size <= self.position:
            return restarted, []
        skipped = False
        with open(self.path, "rb") as handle:
            if first and info.st_size > TAIL_BYTES and encoding != "utf-16":
                self.position = info.st_size - TAIL_BYTES
                skipped = True
            handle.seek(self.position)
            data = handle.read(TAIL_BYTES)
            self.position = handle.tell()
        text = self.partial + self.decoder.decode(data)
        pieces = text.split("\n")
        self.partial = pieces.pop()
        if skipped and pieces:
            pieces = pieces[1:]   # started in the middle of a line
        lines = []
        for line in pieces:
            line = line.rstrip("\r")
            if not line.startswith((" ", "\t")):   # indented lines keep their parent's level
                found = _LEVEL.search(line[:200])
                self.level = _NAMES[found.group(1).lower()] if found else "Other"
            lines.append((self.level, line))
        return restarted, lines


class LogPanel(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        self.reader: LogReader | None = None
        self.lines: deque[tuple[str, str]] = deque(maxlen=MAX_LINES)
        self.pattern: re.Pattern | None = None

        self.name = QLabel("No file")
        self.filter = QLineEdit(placeholderText="Show only lines containing...")
        self.filter.setClearButtonEnabled(True)
        self.regex = QCheckBox("Regex")
        self.levels = {level: QCheckBox(level, checked=True) for level in LEVELS}
        self.follow = QCheckBox("Follow", checked=True)
        choose = QPushButton("Open Log...")
        choose.clicked.connect(self.choose)

        row = QHBoxLayout()
        row.addWidget(choose)
        row.addWidget(self.name)
        row.addWidget(self.filter, 1)
        row.addWidget(self.regex)
        for box in self.levels.values():
            row.addWidget(box)
            box.toggled.connect(self.render)
        row.addWidget(self.follow)

        self.view = QPlainTextEdit(readOnly=True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setMaximumBlockCount(MAX_LINES)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 0)
        layout.addLayout(row)
        layout.addWidget(self.view)

        self.filter.textChanged.connect(self.render)
        self.regex.toggled.connect(self.render)
        self.timer = QTimer(self, interval=800)
        self.timer.timeout.connect(self.poll)

    def choose(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Log", "",
                                              "Log files (*.log *.txt);;All files (*.*)")
        if path:
            self.watch(path)

    def watch(self, path: str) -> None:
        self.reader = LogReader(os.path.abspath(path))
        self.lines.clear()
        self.view.clear()
        self.view.setFont(theme.editor_font(10))
        self.name.setText(os.path.basename(path))
        self.name.setToolTip(path)
        self.poll()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.reader:
            self.timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.timer.stop()

    def poll(self) -> None:
        if self.reader is None:
            return
        try:
            restarted, lines = self.reader.poll()
        except OSError:
            return   # briefly missing while being rotated
        if restarted:
            self.lines.clear()
            self.view.clear()
        if lines:
            self.lines.extend(lines)
            self._append(lines)

    def _matches(self, level: str, line: str) -> bool:
        if not self.levels[level].isChecked():
            return False
        text = self.filter.text()
        if not text:
            return True
        if self.pattern is not None:
            return bool(self.pattern.search(line[:5000]))
        return text.lower() in line.lower()

    def render(self) -> None:
        self.pattern = None
        self.filter.setStyleSheet("")
        if self.regex.isChecked() and self.filter.text():
            try:
                self.pattern = re.compile(self.filter.text(), re.IGNORECASE)
            except re.error:
                self.filter.setStyleSheet("color: #d0453a;")
                return
        self.view.clear()
        self._append(self.lines)

    def _append(self, lines) -> None:
        shown = [(level, line) for level, line in lines if self._matches(level, line)]
        if not shown:
            return
        palette = theme.colors(self.window_.dark)
        colours = {"Error": palette["removed"], "Warning": "#d98200", "Info": palette["text"],
                   "Debug": palette["muted"], "Other": palette["text"]}
        bar = self.view.verticalScrollBar()
        position = bar.value()
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()
        for level, line in shown[-MAX_LINES:]:
            style = QTextCharFormat()
            style.setForeground(QColor(colours[level]))
            style.setFontWeight(QFont.Weight.Bold if level == "Error" else QFont.Weight.Normal)
            if not self.view.document().isEmpty():
                cursor.insertBlock()
            cursor.insertText(line[:5000], style)
        cursor.endEditBlock()
        bar.setValue(bar.maximum() if self.follow.isChecked() else position)
