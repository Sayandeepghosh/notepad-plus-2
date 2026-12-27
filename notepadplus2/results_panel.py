"""Search results for Find in Files, with a preview of each replacement."""

from __future__ import annotations

import os
import re

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import APP_NAME, findfiles, searching, textio

_ROLE = Qt.ItemDataRole.UserRole


class _Worker(QThread):
    done = pyqtSignal(object, object)   # results, summary

    def __init__(self, parent, arguments: tuple) -> None:
        super().__init__(parent)
        self.arguments = arguments

    def run(self) -> None:
        results, summary = findfiles.search(*self.arguments,
                                            cancelled=self.isInterruptionRequested)
        self.done.emit(results, summary)


def _line_around(text: str, start: int, end: int) -> tuple[str, str]:
    """The parts of the line before and after a match."""
    left = max(text.rfind("\n", 0, start), text.rfind("\r", 0, start)) + 1
    stop = re.compile(r"[\r\n]").search(text, end)
    return text[left:start], text[end:stop.start() if stop else len(text)]


def _shown(text: str) -> str:
    return text.replace("\r", "").replace("\n", "\u23ce").replace("\t", "    ")[:300]


class ResultsPanel(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        self.results: list[findfiles.FileHits] = []
        self.mode = searching.NORMAL
        self.worker: _Worker | None = None
        self.journal: list[tuple[str, bytes, str]] = []   # path, old bytes, new digest

        self.summary = QLabel("Use Search > Find in Files.")
        self.template = QLineEdit(placeholderText="Replace with")
        self.template.textChanged.connect(self._preview)
        self.replace_button = QPushButton("Replace Checked", enabled=False)
        self.replace_button.clicked.connect(self.replace_checked)
        self.undo_button = QPushButton("Undo Replace", enabled=False)
        self.undo_button.clicked.connect(self.undo_replace)
        self.cancel_button = QPushButton("Cancel", visible=False)
        self.cancel_button.clicked.connect(self.cancel)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File / Line", "Current", "After replace"])
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(0, 260)
        self.tree.setColumnWidth(1, 420)
        self.tree.itemDoubleClicked.connect(self._open)

        row = QHBoxLayout()
        row.addWidget(self.summary, 1)
        for widget in (self.cancel_button, self.template, self.replace_button,
                       self.undo_button):
            row.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 0)
        layout.addLayout(row)
        layout.addWidget(self.tree)

    # searching -------------------------------------------------------------
    def start(self, folder: str, filters: str, recursive: bool, hidden: bool,
              pattern: re.Pattern, mode: str, template: str) -> None:
        self.cancel(wait=True)
        self.tree.clear()
        self.results = []
        self.mode = mode
        self.template.setText(template)
        self.replace_button.setEnabled(False)
        self.summary.setText(f"Searching {folder} ...")
        self.cancel_button.show()
        open_texts = {os.path.normcase(os.path.realpath(e.path)): (e.text(), e.encoding)
                      for e in self.window_.documents() if e.path}
        self.worker = _Worker(self, (folder, findfiles.parse_filters(filters), recursive,
                                     hidden, pattern, open_texts))
        self.worker.done.connect(self._show)
        self.worker.start()

    def cancel(self, wait: bool = False) -> None:
        if self.worker is None:
            return
        self.worker.requestInterruption()
        if wait:
            self.worker.done.disconnect()
            self.worker.wait()
            self.worker.deleteLater()
            self.worker = None
            self.cancel_button.hide()

    def _show(self, results, summary) -> None:
        self.worker.wait()
        self.worker.deleteLater()
        self.worker = None
        self.cancel_button.hide()
        self.results = results
        self.tree.setUpdatesEnabled(False)
        flags = Qt.ItemFlag.ItemIsUserCheckable
        for file_number, hits in enumerate(results):
            parent = QTreeWidgetItem(self.tree, [f"{hits.path}  ({len(hits.matches)})"])
            parent.setFlags(parent.flags() | flags | Qt.ItemFlag.ItemIsAutoTristate)
            parent.setToolTip(0, hits.path)
            parent.setData(0, _ROLE, (file_number, None))
            line, previous = 0, 0
            for match_number, match in enumerate(hits.matches):
                chunk = hits.text[previous:match.start]
                line += chunk.count("\n") + chunk.count("\r") - chunk.count("\r\n")
                previous = match.start
                item = QTreeWidgetItem(parent, [f"Line {line + 1}"])
                item.setFlags(item.flags() | flags)
                item.setCheckState(0, Qt.CheckState.Checked)
                item.setData(0, _ROLE, (file_number, match_number))
                item.setData(1, _ROLE, line)
            parent.setFirstColumnSpanned(True)
            parent.setExpanded(len(results) <= 200)
        self.tree.setUpdatesEnabled(True)
        text = (f"{summary.matches:,} matches in {len(results):,} files "
                f"({summary.searched:,} searched")
        text += f", {summary.skipped:,} skipped)" if summary.skipped else ")"
        if summary.truncated:
            text += f". Stopped at {findfiles.MAX_MATCHES:,} matches."
        if summary.cancelled:
            text += ". Cancelled."
        self.summary.setText(text)
        self.replace_button.setEnabled(bool(results))
        self._preview()

    def _preview(self) -> None:
        dark = self.window_.dark
        red = QBrush(QColor("#4a2a2c" if dark else "#fde4e1"))
        green = QBrush(QColor("#28401f" if dark else "#e0f2dc"))
        template = self.template.text()
        for top in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(top)
            hits = self.results[parent.data(0, _ROLE)[0]]
            for row in range(parent.childCount()):
                item = parent.child(row)
                match = hits.matches[item.data(0, _ROLE)[1]]
                before, after = _line_around(hits.text, match.start, match.end)
                item.setText(1, _shown(before + hits.text[match.start:match.end] + after))
                try:
                    new = findfiles.edits_for(hits, [match], template, self.mode)[0][2]
                    item.setText(2, _shown(before + new + after))
                except (re.error, IndexError):
                    item.setText(2, "(the replacement refers to a missing group)")
                item.setBackground(1, red)
                item.setBackground(2, green)

    def _open(self, item: QTreeWidgetItem, _column: int) -> None:
        file_number, match_number = item.data(0, _ROLE)
        hits = self.results[file_number]
        self.window_.open_path(hits.path)
        editor = self.window_.find_open(hits.path)
        if editor is None or match_number is None:
            return
        editor.go_to_line(item.data(1, _ROLE))
        if editor.text() == hits.text:
            match = hits.matches[match_number]
            editor.select_chars(match.start, match.end)

    # replacing -------------------------------------------------------------
    def _checked(self) -> list[tuple[findfiles.FileHits, list]]:
        chosen = []
        for top in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(top)
            hits = self.results[parent.data(0, _ROLE)[0]]
            matches = [hits.matches[parent.child(row).data(0, _ROLE)[1]]
                       for row in range(parent.childCount())
                       if parent.child(row).checkState(0) == Qt.CheckState.Checked]
            if matches:
                chosen.append((hits, matches))
        return chosen

    def replace_checked(self) -> None:
        chosen = self._checked()
        if not chosen:
            self.summary.setText("Nothing is checked.")
            return
        total = sum(len(matches) for _, matches in chosen)
        answer = QMessageBox.question(
            self.window_, APP_NAME,
            f"Replace {total:,} match(es) in {len(chosen):,} file(s)?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        template = self.template.text()
        done, skipped, unsaved, journal = 0, [], [], []
        for hits, matches in chosen:
            try:
                edits = findfiles.edits_for(hits, matches, template, self.mode)
                editor = self.window_.find_open(hits.path)
                if editor is not None:
                    if editor.text() != hits.text:
                        raise ValueError("changed since the search")
                    was_clean = not editor.dirty
                    editor.splice(hits.text, edits)
                    if was_clean:
                        old = textio.read_bytes(hits.path)
                        if not self.window_.save(editor):
                            raise ValueError("replaced in the tab but not saved")
                        journal.append((hits.path, old, editor.disk_hash))
                    else:
                        unsaved.append(hits.path)
                else:
                    old = textio.read_bytes(hits.path)
                    if textio.digest(old) != hits.digest:
                        raise ValueError("changed since the search")
                    new = textio.encode(findfiles.apply_edits(hits.text, edits), hits.encoding)
                    self.window_.remember_version(hits.path, old)
                    textio.write_atomic(hits.path, new)
                    self.window_.remember_version(hits.path, new)
                    journal.append((hits.path, old, textio.digest(new)))
                done += len(matches)
            except (OSError, ValueError, re.error, IndexError) as error:
                skipped.append(f"{hits.path}: {error}")
        if journal:
            self.journal = journal
        self.undo_button.setEnabled(bool(self.journal))
        self.replace_button.setEnabled(False)   # positions are stale now
        self.tree.clear()
        self.results = []
        message = f"Replaced {done:,} match(es)."
        if unsaved:
            message += (f" {len(unsaved)} open file(s) had unsaved changes, so they were "
                        "changed in the tab only (Ctrl+Z there undoes it).")
        if skipped:
            message += f" Skipped {len(skipped)} file(s)."
            QMessageBox.warning(self.window_, APP_NAME, "Skipped:\n\n" + "\n".join(skipped[:15]))
        self.summary.setText(message)

    def undo_replace(self) -> None:
        restored, skipped = 0, []
        for path, old, new_digest in self.journal:
            try:
                editor = self.window_.find_open(path)
                if editor is not None and editor.dirty:
                    raise ValueError("has unsaved changes")
                if textio.digest(textio.read_bytes(path)) != new_digest:
                    raise ValueError("changed since the replace")
                textio.write_atomic(path, old)
                self.window_.remember_version(path, old)
                if editor is not None:
                    self.window_.reload_editor(editor)
                restored += 1
            except (OSError, ValueError) as error:
                skipped.append(f"{path}: {error}")
        self.journal = []
        self.undo_button.setEnabled(False)
        self.summary.setText(f"Restored {restored} file(s)."
                             + (f" Skipped {len(skipped)}." if skipped else ""))
        if skipped:
            QMessageBox.warning(
                self.window_, APP_NAME, "Not restored (see Local History):\n\n"
                + "\n".join(skipped[:15]))
