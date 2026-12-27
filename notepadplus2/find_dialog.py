"""The floating, resizable Find window: Find, Replace, Find in Files and Mark."""

from __future__ import annotations

import os
import re

from PyQt6.Qsci import QsciScintilla
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
                             QGridLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton,
                             QTabBar, QVBoxLayout, QWidget)

from . import searching
from .editor import EOL_TEXT, MARK_INDICATOR, Editor

FIND, REPLACE, FILES, MARK = 0, 1, 2, 3
_TITLES = ("Find", "Replace", "Find in Files", "Mark")


def _char_to_byte(text: str, positions: list[int]) -> list[int]:
    """Convert ascending character offsets to Scintilla's UTF-8 byte offsets."""
    result, chars, total = [], 0, 0
    for position in positions:
        total += len(text[chars:position].encode("utf-8"))
        chars = position
        result.append(total)
    return result


class FindDialog(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window_ = window
        self.setMinimumWidth(560)

        self.tabs = QTabBar(expanding=False, drawBase=True)
        for title in _TITLES:
            self.tabs.addTab(title)
        self.tabs.currentChanged.connect(self._tab_changed)

        self.find_box = self._history_box()
        self.replace_box = self._history_box()
        self.folder_box = self._history_box()
        self.filter_box = self._history_box()
        self.filter_box.setEditText("*.*")

        self.match_case = QCheckBox("Match case")
        self.whole_word = QCheckBox("Whole word only")
        self.wrap = QCheckBox("Wrap around", checked=True)
        self.in_selection = QCheckBox("In selection (count, replace all, mark)")
        self.subfolders = QCheckBox("In all subfolders", checked=True)
        self.hidden = QCheckBox("In hidden files and folders")
        self.bookmark_lines = QCheckBox("Bookmark lines")

        browse = QPushButton("...", autoDefault=False)
        browse.setFixedWidth(32)
        browse.clicked.connect(self._browse)
        folder_row = QWidget()
        row = QHBoxLayout(folder_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.folder_box, 1)
        row.addWidget(browse)

        self.modes = QButtonGroup(self)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Search mode"))
        for index, (label, mode) in enumerate((("Normal", searching.NORMAL),
                                               ("Extended (\\n, \\t)", searching.EXTENDED),
                                               ("Regular expression", searching.REGEX))):
            button = QRadioButton(label, checked=index == 0)
            button.setProperty("mode", mode)
            self.modes.addButton(button)
            mode_row.addWidget(button)
        mode_row.addStretch()

        fields = QGridLayout()
        # widget -> the tabs it appears on
        self.visibility: list[tuple[QWidget, tuple[int, ...]]] = []
        for number, (label, widget, tabs) in enumerate((
                ("Find what", self.find_box, (FIND, REPLACE, FILES, MARK)),
                ("Replace with", self.replace_box, (REPLACE, FILES)),
                ("Filters", self.filter_box, (FILES,)),
                ("Folder", folder_row, (FILES,)),
                (None, self.match_case, (FIND, REPLACE, FILES, MARK)),
                (None, self.whole_word, (FIND, REPLACE, FILES, MARK)),
                (None, self.wrap, (FIND, REPLACE)),
                (None, self.in_selection, (FIND, REPLACE, MARK)),
                (None, self.subfolders, (FILES,)),
                (None, self.hidden, (FILES,)),
                (None, self.bookmark_lines, (MARK,)))):
            if label:
                caption = QLabel(label)
                fields.addWidget(caption, number, 0)
                self.visibility.append((caption, tabs))
            fields.addWidget(widget, number, 1)
            self.visibility.append((widget, tabs))
        fields.setColumnStretch(1, 1)
        fields.setRowStretch(fields.rowCount(), 1)

        buttons = QVBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for name, slot, tabs in (
                ("Find Next", lambda: self.find_next(), (FIND, REPLACE)),
                ("Find Previous", lambda: self.find_next(backwards=True), (FIND, REPLACE)),
                ("Count", self.count, (FIND, REPLACE)),
                ("Replace", self.replace_one, (REPLACE,)),
                ("Replace All", self.replace_all, (REPLACE,)),
                ("Find All", self.find_in_files, (FILES,)),
                ("Mark All", self.mark_all, (MARK,)),
                ("Clear Marks", self.clear_marks, (MARK,))):
            button = QPushButton(name, autoDefault=False)
            button.clicked.connect(slot)
            self.buttons[name] = button
            self.visibility.append((button, tabs))
            buttons.addWidget(button)
        buttons.addStretch()

        top = QHBoxLayout()
        top.addLayout(fields, 1)
        top.addLayout(buttons)

        self.status = QLabel()
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addLayout(top)
        layout.addLayout(mode_row)
        layout.addWidget(self.status)
        self._tab_changed(FIND)

    def add_shortcuts(self, window) -> None:
        """Keep the search keys working while this window has the focus."""
        for keys, slot in (("F3", lambda: self.find_next()),
                           ("Shift+F3", lambda: self.find_next(backwards=True)),
                           ("Ctrl+F", lambda: self.open(FIND)),
                           ("Ctrl+H", lambda: self.open(REPLACE)),
                           ("Ctrl+Shift+F", lambda: self.open(FILES)),
                           ("Ctrl+M", lambda: self.open(MARK))):
            QShortcut(QKeySequence(keys), self, activated=slot)

    @staticmethod
    def _history_box() -> QComboBox:
        box = QComboBox(editable=True)
        box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        box.setCompleter(None)
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        return box

    def open(self, tab: int) -> None:
        editor = self.window_.current_editor()
        if editor is not None and editor.hasSelectedText():
            selected = editor.selectedText()
            if "\n" not in selected and "\r" not in selected:
                self.find_box.setEditText(selected)
        if not self.folder_box.currentText():
            self.folder_box.setEditText(os.path.normpath(self.window_._start_folder()))
        self.tabs.setCurrentIndex(tab)
        self._tab_changed(tab)
        self.show()
        self.raise_()
        self.activateWindow()
        self.find_box.setFocus()
        self.find_box.lineEdit().selectAll()

    def _tab_changed(self, tab: int) -> None:
        self.setWindowTitle(_TITLES[tab])
        for widget, tabs in self.visibility:
            widget.setVisible(tab in tabs)
        primary = {FILES: "Find All", MARK: "Mark All"}.get(tab, "Find Next")
        for name, button in self.buttons.items():
            button.setDefault(name == primary)
        self.status.clear()
        self.adjustSize()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Search Folder",
                                                  self.folder_box.currentText())
        if folder:
            self.folder_box.setEditText(os.path.normpath(folder))

    # search ---------------------------------------------------------------
    @property
    def mode(self) -> str:
        return self.modes.checkedButton().property("mode")

    def _remember(self, box: QComboBox) -> None:
        text = box.currentText()
        if not text:
            return
        index = box.findText(text, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchCaseSensitive)
        if index >= 0:
            box.removeItem(index)
        box.insertItem(0, text)
        box.setCurrentIndex(0)

    def _pattern(self) -> re.Pattern | None:
        term = self.find_box.currentText()
        if not term:
            self._say("Type something to find.")
            return None
        self._remember(self.find_box)
        try:
            return searching.build_pattern(
                term, self.mode, self.match_case.isChecked(), self.whole_word.isChecked())
        except re.error as error:
            self._say(f"Invalid regular expression: {error}", problem=True)
            return None

    def _search(self) -> tuple[Editor, str, list[searching.Match]] | None:
        editor = self.window_.current_editor()
        pattern = self._pattern()
        if editor is None or pattern is None:
            return None
        text = editor.text()
        return editor, text, searching.find_all(pattern, text)

    def _selection(self, editor: Editor, text: str) -> tuple[int, int]:
        data = text.encode("utf-8")
        return tuple(
            len(data[:editor.SendScintilla(message)].decode("utf-8", "ignore"))
            for message in (QsciScintilla.SCI_GETSELECTIONSTART,
                            QsciScintilla.SCI_GETSELECTIONEND))

    def find_next(self, backwards: bool = False) -> None:
        found = self._search()
        if found is None:
            return
        editor, text, matches = found
        start, end = self._selection(editor, text)
        match = searching.next_match(matches, start, end, backwards, self.wrap.isChecked())
        if match is None:
            self._say("No match found." if not matches else "Reached the end.", problem=True)
            return
        first, last = _char_to_byte(text, [match.start, match.end])
        send = editor.SendScintilla
        line = send(QsciScintilla.SCI_LINEFROMPOSITION, first)
        editor.ensureLineVisible(line)
        send(QsciScintilla.SCI_SETSEL, first, last)
        self._say(f"Match {matches.index(match) + 1} of {len(matches)}")

    def _scoped(self, editor: Editor, text: str, matches: list) -> list | None:
        if not self.in_selection.isChecked():
            return matches
        if not editor.hasSelectedText():
            self._say("Select some text first, or turn off 'In selection'.", problem=True)
            return None
        start, end = self._selection(editor, text)
        return [m for m in matches if m.start >= start and m.end <= end]

    def count(self) -> None:
        found = self._search()
        if found is None:
            return
        scoped = self._scoped(*found)
        if scoped is not None:
            self._say(f"{len(scoped)} match{'es' if len(scoped) != 1 else ''}")

    def mark_all(self) -> None:
        found = self._search()
        if found is None:
            return
        editor, text, matches = found
        scoped = self._scoped(editor, text, matches)
        if scoped is None:
            return
        editor.clear_indicator(MARK_INDICATOR)
        offsets = _char_to_byte(text, [p for m in scoped for p in (m.start, m.end)])
        lines = set()
        for start, end in zip(offsets[::2], offsets[1::2]):
            editor.fill_indicator(MARK_INDICATOR, start, end)
            lines.add(editor.SendScintilla(QsciScintilla.SCI_LINEFROMPOSITION, start))
        if self.bookmark_lines.isChecked():
            marked = set(editor.bookmarks())
            for line in lines - marked:
                editor.toggle_bookmark(line)
        self._say(f"Marked {len(scoped)} match{'es' if len(scoped) != 1 else ''}")

    def clear_marks(self) -> None:
        editor = self.window_.current_editor()
        editor.clear_indicator(MARK_INDICATOR)
        self._say("Marks cleared.")

    def find_in_files(self) -> None:
        pattern = self._pattern()
        if pattern is None:
            return
        folder = self.folder_box.currentText().strip().strip('"')
        if not os.path.isdir(folder):
            self._say("That folder does not exist.", problem=True)
            return
        self._remember(self.folder_box)
        self._remember(self.filter_box)
        self.window_.show_results()
        self.window_.results.start(
            os.path.abspath(folder), self.filter_box.currentText(), self.subfolders.isChecked(),
            self.hidden.isChecked(), pattern, self.mode, self.replace_box.currentText())
        self.close()

    def _apply(self, editor: Editor, text: str, matches: list) -> bool:
        self._remember(self.replace_box)
        template = self.replace_box.currentText()
        try:
            new = [searching.replacement(m, template, self.mode, EOL_TEXT[editor.eol])
                   for m in matches]
        except (re.error, IndexError):
            self._say("The replacement refers to a group that does not exist.", problem=True)
            return False
        editor.splice(text, [(m.start, m.end, n) for m, n in zip(matches, new)])
        if len(matches) == 1:
            caret = len((text[:matches[0].start] + new[0]).encode("utf-8"))
            editor.SendScintilla(QsciScintilla.SCI_SETSEL, caret, caret)
        return True

    def replace_one(self) -> None:
        found = self._search()
        if found is None:
            return
        editor, text, matches = found
        selection = self._selection(editor, text)
        current = [m for m in matches if (m.start, m.end) == selection]
        if current and not self._apply(editor, text, current):
            return
        self.find_next()

    def replace_all(self) -> None:
        found = self._search()
        if found is None:
            return
        editor = found[0]
        scoped = self._scoped(*found)
        if scoped is None or not self._apply(editor, found[1], scoped):
            return
        count = len(scoped)
        self._say(f"Replaced {count} match{'es' if count != 1 else ''}. Ctrl+Z undoes them all.")

    def _say(self, message: str, problem: bool = False) -> None:
        self.status.setText(message)
        self.status.setStyleSheet("color: #d0453a;" if problem else "")
        if not self.isVisible():
            self.window_.statusBar().showMessage(message, 4000)
