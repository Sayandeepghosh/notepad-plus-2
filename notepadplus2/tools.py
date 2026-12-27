"""The Tools menu: command search, compare, history, formatting, previews and more."""

from __future__ import annotations

import datetime
import os

from PyQt6.Qsci import QsciPrinter, QsciScintilla
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QDialog, QDockWidget, QFileDialog, QInputDialog, QListWidget,
                             QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from . import APP_NAME, formatting, textio
from .diffview import DiffWindow
from .editor import ERROR_INDICATOR, EOL_TEXT, Editor
from .gitmarks import GitMarks
from .history import History
from .intel import CodeIntelligence
from .logview import LogPanel
from .palette import CommandPalette
from .previews import PreviewPanel


class Tools(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window_ = window
        self.history = History(window.store.root)
        self.git = GitMarks(self)
        self.intel = CodeIntelligence(self)
        self.intel.enabled = bool(window.settings.get("intelligence", True))
        self.intel.message.connect(lambda text: window.statusBar().showMessage(text, 8000))
        self.intel.problemsChanged.connect(lambda _: window._update_status())
        self.intel.openLocation.connect(self._open_location)
        self.palette = CommandPalette(window)
        self.preview = PreviewPanel()
        self.log = LogPanel(window)
        self.preview_dock = self._dock("Preview", "preview", self.preview,
                                       Qt.DockWidgetArea.RightDockWidgetArea)
        # A column of its own, so the preview gets the full height.
        window.splitDockWidget(window.function_dock, self.preview_dock,
                               Qt.Orientation.Horizontal)
        self.preview_dock.hide()
        self.log_dock = self._dock("Log Viewer", "log", self.log,
                                   Qt.DockWidgetArea.BottomDockWidgetArea)

    def _dock(self, title: str, name: str, widget, area) -> QDockWidget:
        dock = QDockWidget(title, self.window_)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.window_.addDockWidget(area, dock)
        dock.hide()
        return dock

    def build_menu(self, menu) -> list:
        """Fill the Tools menu; returns the actions that belong on the toolbar."""
        action = self.window_._action
        action(menu, "Command Search...", self.palette.open, "Ctrl+Shift+A")
        menu.addSeparator()
        compare = action(menu, "Compare With...", self.compare_with, "Ctrl+Alt+C", "compare")
        action(menu, "Compare With Saved File", self.compare_saved)
        history = action(menu, "Local History...", self.local_history, "Ctrl+Alt+H",
                         "history")
        action(menu, "Show Git Changes", self.git_changes, "Ctrl+Alt+G")
        menu.addSeparator()
        action(menu, "Format JSON / XML", self.format_document, "Ctrl+Alt+Shift+F")
        action(menu, "Minify JSON", lambda: self.format_document(minify=True))
        action(menu, "Validate JSON / XML", self.validate, "Ctrl+Alt+V")
        menu.addSeparator()
        action(menu, "Preview Markdown / CSV", self.show_preview, "Ctrl+Alt+P")
        action(menu, "Log Viewer", self.show_log, "Ctrl+Alt+L")
        menu.addSeparator()
        action(menu, "Complete Word or Code",
               lambda: self.intel.complete(self.window_.current_editor()), "Ctrl+Space")
        action(menu, "Go to Definition",
               lambda: self.intel.definition(self.window_.current_editor()), "F12")
        action(menu, "Next Problem",
               lambda: self.intel.next_problem(self.window_.current_editor()), "F8")
        toggle = action(menu, "Code Intelligence", lambda _: None, checkable=True)
        toggle.setChecked(self.intel.enabled)
        toggle.toggled.connect(
            lambda on: self.intel.set_enabled(on, self.window_.documents()))
        return [compare, history]

    # following the current document ----------------------------------------
    def attach_view(self, editor: Editor) -> None:
        self.intel.attach_view(editor)
        editor.textChanged.connect(lambda e=editor: self._changed(e))

    def _changed(self, editor: Editor) -> None:
        if editor is self.git.editor:
            self.git.schedule()
            self.preview.schedule()

    def current_changed(self, editor: Editor) -> None:
        if editor is not self.git.editor:
            self.preview.set_editor(editor)
        self.git.set_editor(editor)
        self.intel.update(editor)

    def shutdown(self) -> None:
        self.log.stop()
        self.intel.shutdown()

    def _open_location(self, path: str, line: int, column: int) -> None:
        if path:
            self.window_.open_path(path)
        editor = self.window_.find_open(path) if path else self.window_.current_editor()
        if editor is None:
            return
        editor.go_to_line(line)
        editor.SendScintilla(QsciScintilla.SCI_GOTOPOS, self.intel.byte_position(
            editor, {"line": line, "character": column}))

    # compare ---------------------------------------------------------------
    def _diff(self, title: str, left_name: str, left: str, right_name: str,
              right: str) -> DiffWindow:
        window = DiffWindow(self.window_, title, left_name, left, right_name, right,
                            self.window_.dark)
        window.show()
        return window

    def compare_with(self) -> None:
        editor = self.window_.current_editor()
        others = [e for e in self.window_.documents() if e.state is not editor.state]
        labels = [e.path or e.title for e in others] + ["Choose a file..."]
        choice, ok = QInputDialog.getItem(self.window_, "Compare",
                                          f"Compare {editor.title} with:", labels, 0, False)
        if not ok:
            return
        index = labels.index(choice)
        if index < len(others):
            name, text = choice, others[index].text()
        else:
            name, _ = QFileDialog.getOpenFileName(self.window_, "Compare With")
            if not name:
                return
            try:
                text = textio.decode(textio.read_bytes(name))[0]
            except (OSError, ValueError) as error:
                QMessageBox.warning(self.window_, APP_NAME, f"Could not read it.\n\n{error}")
                return
        self._diff("Compare", editor.path or editor.title, editor.text(), name, text)

    def compare_saved(self) -> None:
        editor = self.window_.current_editor()
        if not editor.path:
            self.window_.statusBar().showMessage("This document has not been saved yet.", 4000)
            return
        try:
            text = textio.decode(textio.read_bytes(editor.path), editor.encoding)[0]
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.window_, APP_NAME, f"Could not read it.\n\n{error}")
            return
        self._diff("Unsaved changes", "Saved file", text, "Editor", editor.text())

    def git_changes(self) -> None:
        editor = self.window_.current_editor()
        head = self.git.committed(editor)
        if head is None:
            self.window_.statusBar().showMessage(
                "No committed version of this file was found.", 4000)
            return
        self._diff("Git changes", "Last commit (HEAD)", head, "Editor", editor.text())

    # local history ---------------------------------------------------------
    def remember(self, path: str, data: bytes) -> None:
        try:
            self.history.add(path, data)
        except (OSError, ValueError) as error:
            # History is a convenience; it must never block saving the file itself.
            self.window_.statusBar().showMessage(f"Local history not updated: {error}", 8000)

    def local_history(self) -> None:
        editor = self.window_.current_editor()
        versions = self.history.versions(editor.path) if editor.path else []
        if not versions:
            self.window_.statusBar().showMessage(
                "No history yet. A version is kept each time you save.", 5000)
            return
        dialog = QDialog(self.window_)
        dialog.setWindowTitle(f"Local History: {editor.title}")
        dialog.resize(420, 380)
        listing = QListWidget()
        for version in reversed(versions):
            when = datetime.datetime.fromtimestamp(version["time"])
            item = QListWidgetItem(f"{when:%Y-%m-%d  %H:%M:%S}     {version['size']:,} bytes")
            item.setData(Qt.ItemDataRole.UserRole, (version["id"], f"{when:%d %b %H:%M:%S}"))
            listing.addItem(item)
        listing.setCurrentRow(0)
        button = QPushButton("Compare and Restore...")
        layout = QVBoxLayout(dialog)
        layout.addWidget(listing)
        layout.addWidget(button)

        def show() -> None:
            version, when = listing.currentItem().data(Qt.ItemDataRole.UserRole)
            try:
                text = textio.decode(self.history.read(editor.path, version),
                                     editor.encoding)[0]
            except (OSError, ValueError, EOFError) as error:
                QMessageBox.warning(dialog, APP_NAME, f"Could not read that version.\n\n{error}")
                return
            dialog.accept()
            diff = self._diff(f"Local History: {editor.title}", f"Version from {when}", text,
                              "Editor", editor.text())

            def restore() -> None:
                if editor not in self.window_.editors():
                    diff.close()   # its tab was closed while comparing
                    return
                editor.splice(editor.text(), [(0, len(editor.text()), text)])
                diff.close()
                self.window_.statusBar().showMessage(
                    "Restored in the editor. Save to keep it, or Ctrl+Z to undo.", 8000)

            diff.add_button("Restore This Version", restore)

        button.clicked.connect(show)
        listing.itemDoubleClicked.connect(lambda _: show())
        dialog.exec()
        dialog.deleteLater()

    # format and validate -----------------------------------------------------
    @staticmethod
    def _kind(editor: Editor, text: str) -> str | None:
        if editor.language == "JSON":
            return "json"
        if editor.language in ("XML",):
            return "xml"
        if editor.language == "Normal text":
            start = text.lstrip()[:1]
            return "json" if start in ("{", "[") else "xml" if start == "<" else None
        return None

    def _report(self, editor: Editor, error: formatting.FormatError) -> None:
        line = max(0, min(error.line, editor.lines() - 1))
        editor.go_to_line(line)
        body = editor.text(line).rstrip("\r\n")
        column = max(0, min(error.column, len(body)))
        start = editor.SendScintilla(QsciScintilla.SCI_POSITIONFROMLINE, line)
        start += len(body[:column].encode("utf-8"))
        editor.clear_indicator(ERROR_INDICATOR)
        editor.fill_indicator(ERROR_INDICATOR, start, start + 1)
        editor.SendScintilla(QsciScintilla.SCI_GOTOPOS, start)
        QMessageBox.warning(self.window_, APP_NAME,
                            f"Line {line + 1}, column {column + 1}:\n{error}")

    def format_document(self, minify: bool = False) -> None:
        editor = self.window_.current_editor()
        text = editor.text()
        kind = self._kind(editor, text)
        if kind is None or (minify and kind != "json"):
            self.window_.statusBar().showMessage(
                "Formatting works with JSON and XML documents.", 4000)
            return
        indent = "\t" if editor.indentationsUseTabs() else " " * editor.tabWidth()
        try:
            if kind == "json":
                result = formatting.format_json(text, indent, minify)
            else:
                result = formatting.format_xml(text, indent)
        except formatting.FormatError as error:
            self._report(editor, error)
            return
        except RecursionError:
            QMessageBox.warning(self.window_, APP_NAME, "Nested too deeply to format.")
            return
        result = result.replace("\r\n", "\n").replace("\n", EOL_TEXT[editor.eol])
        if result != text:
            editor.splice(text, [(0, len(text), result)])

    def validate(self) -> None:
        editor = self.window_.current_editor()
        text = editor.text()
        kind = self._kind(editor, text)
        if kind is None:
            self.window_.statusBar().showMessage(
                "Validation works with JSON and XML documents.", 4000)
            return
        try:
            (formatting.check_json if kind == "json" else formatting.check_xml)(text)
        except formatting.FormatError as error:
            self._report(editor, error)
            return
        editor.clear_indicator(ERROR_INDICATOR)
        self.window_.statusBar().showMessage(f"Valid {kind.upper()}.", 5000)

    # panels ------------------------------------------------------------------
    def show_preview(self) -> None:
        self.preview_dock.show()
        self.preview_dock.raise_()
        self.preview.set_editor(self.window_.current_editor())
        # Name the neighbours too, or Qt squeezes them to make room.
        window = self.window_
        window.resizeDocks([window.map_dock, window.function_dock, self.preview_dock],
                           [100, 200, window.width() // 3], Qt.Orientation.Horizontal)

    def show_log(self) -> None:
        self.log_dock.show()
        self.log_dock.raise_()
        editor = self.window_.current_editor()
        if editor.path:
            self.log.watch(editor.path)

    # printing ----------------------------------------------------------------
    def print_document(self) -> None:
        editor = self.window_.current_editor()
        printer = QsciPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(editor.title)
        if QPrintDialog(printer, self.window_).exec() != QDialog.DialogCode.Accepted:
            return
        # Dark-theme colours would be unreadable on white paper.
        mode = (QsciScintilla.SC_PRINT_BLACKONWHITE if editor.dark
                else QsciScintilla.SC_PRINT_COLOURONWHITE)
        editor.SendScintilla(QsciScintilla.SCI_SETPRINTCOLOURMODE, mode)
        printer.setWrapMode(QsciScintilla.WrapMode.WrapWord)
        if not printer.printRange(editor):
            QMessageBox.warning(self.window_, APP_NAME, "Printing failed.")
