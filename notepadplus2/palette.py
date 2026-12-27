"""Command search: type part of a menu command's name and press Enter."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (QApplication, QDialog, QLineEdit, QListWidget, QListWidgetItem,
                             QVBoxLayout)


def collect(menubar) -> list[tuple[str, QAction]]:
    found: list[tuple[str, QAction]] = []

    def walk(actions, trail: list[str]) -> None:
        for action in actions:
            name = action.text().split("\t")[0].replace("&&", "\0").replace("&", "")
            name = name.replace("\0", "&")
            if action.menu() is not None:
                walk(action.menu().actions(), trail + [name])
            elif name and action.isEnabled() and not action.isSeparator():
                found.append((" > ".join(trail + [name]), action))

    walk(menubar.actions(), [])
    return found


def score(query: str, label: str) -> int | None:
    """Lower is better; None when the letters do not appear in order."""
    label = label.lower()
    words = query.lower().split()
    if all(word in label for word in words):
        leaf = label.rsplit(" > ", 1)[-1]
        return 0 if leaf.startswith(words[0] if words else "") else 1
    position = 0
    for letter in "".join(words):
        position = label.find(letter, position) + 1
        if not position:
            return None
    return 2 + position


class CommandPalette(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window, Qt.WindowType.Popup)
        self.window_ = window
        self.commands: list[tuple[str, QAction]] = []
        self.query = QLineEdit(placeholderText="Type a command")
        self.list = QListWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.query)
        layout.addWidget(self.list)
        self.query.textChanged.connect(self._filter)
        self.query.installEventFilter(self)
        self.list.itemClicked.connect(self._run)

    def open(self) -> None:
        self.commands = collect(self.window_.menuBar())
        width = min(620, self.window_.width() - 40)
        self.resize(width, 380)
        corner = self.window_.mapToGlobal(self.window_.rect().topLeft())
        self.move(corner.x() + (self.window_.width() - width) // 2, corner.y() + 80)
        self.query.clear()
        self._filter()
        self.show()
        self.query.setFocus()

    def _filter(self) -> None:
        text = self.query.text()
        ranked = [(score(text, label), n) for n, (label, _) in enumerate(self.commands)]
        self.list.clear()
        for _, n in sorted((s, n) for s, n in ranked if s is not None)[:200]:
            label, action = self.commands[n]
            keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            item = QListWidgetItem(f"{label}    {keys}" if keys else label)
            item.setData(Qt.ItemDataRole.UserRole, n)
            self.list.addItem(item)
        self.list.setCurrentRow(0)

    def _run(self, item: QListWidgetItem | None = None) -> None:
        item = item or self.list.currentItem()
        if item is None:
            return
        _, action = self.commands[item.data(Qt.ItemDataRole.UserRole)]
        self.close()
        QApplication.processEvents()   # give focus back to the editor first
        action.trigger()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.query and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                QApplication.sendEvent(self.list, event)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._run()
                return True
        return super().eventFilter(obj, event)
