"""The application window: views, file handling, session, menus and status bar."""

from __future__ import annotations

import base64
import os
import sys

from PyQt6.Qsci import QsciMacro, QsciScintilla
from PyQt6.QtCore import QByteArray, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PyQt6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QInputDialog,
                             QLabel, QMainWindow, QMenu, QMessageBox, QSplitter,
                             QToolBar, QToolButton)

from . import APP_NAME, __version__, languages, textio, theme
from .editor import Editor
from .find_dialog import FILES, FIND, MARK, REPLACE, FindDialog
from .icons import icon
from .panels import DocumentMap, FunctionList
from .results_panel import ResultsPanel
from .session import Store
from .tabs import EditorTabs
from .tools import Tools

_EOL_LABELS = {"CRLF": "Windows (CR LF)", "LF": "Unix (LF)", "CR": "Macintosh (CR)"}
_Button = QMessageBox.StandardButton


class MainWindow(QMainWindow):
    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.settings = store.load_settings()
        self.dark = bool(self.settings.get("dark", False))
        self.zoom = int(self.settings.get("zoom", 0))
        self.recent: list[str] = list(self.settings.get("recent", []))
        self.closed: list[str] = []
        self.macro_text: str = self.settings.get("macro", "")
        self.recorder: QsciMacro | None = None
        self.recording_in: Editor | None = None
        self.active = 0
        self._restoring = True
        self._checking = False
        self._shortcuts: list[QKeySequence] = []
        self._icon_actions: list[tuple[QAction, str]] = []

        self.setAcceptDrops(True)
        self.resize(1200, 760)

        self.views = [EditorTabs(), EditorTabs()]
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        for view in self.views:
            self.splitter.addWidget(view)
            view.currentChanged.connect(self._current_changed)
            view.newRequested.connect(lambda v=view: self.new_document(self.views.index(v)))
            view.closeRequested.connect(self.close_editor)
            view.menuRequested.connect(self._tab_menu)
        self.views[1].hide()
        self.setCentralWidget(self.splitter)

        self.function_list = FunctionList()
        self.document_map = DocumentMap()
        self.map_dock = self._dock("Map", "map", self.document_map)
        self.function_dock = self._dock("Function List", "functions", self.function_list)
        self.splitDockWidget(self.map_dock, self.function_dock, Qt.Orientation.Horizontal)
        self.function_dock.visibilityChanged.connect(lambda _: self.function_list.schedule())

        self.tools = Tools(self)
        self.results = ResultsPanel(self)
        self.results_dock = QDockWidget("Search Results", self)
        self.results_dock.setObjectName("results")
        self.results_dock.setWidget(self.results)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.results_dock)
        self.tabifyDockWidget(self.results_dock, self.tools.log_dock)
        self.results_dock.hide()

        self.find_dialog = FindDialog(self)
        self._build_actions()
        self._build_status_bar()
        self.find_dialog.add_shortcuts(self)

        theme.apply_app_theme(QApplication.instance(), self.dark)
        self._refresh_icons()
        self._restore_window()
        self._restore_session()
        self._restoring = False

        self.snapshot_timer = QTimer(self, interval=7000)
        self.snapshot_timer.timeout.connect(self.snapshot)
        self.snapshot_timer.start()
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self._current_changed()

    def show_results(self) -> None:
        self.results_dock.show()
        self.results_dock.raise_()

    def _dock(self, title: str, name: str, widget) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea
                             | Qt.DockWidgetArea.RightDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        return dock

    # ================================================================ documents
    def editors(self) -> list[Editor]:
        return self.views[0].editors() + self.views[1].editors()

    def current_editor(self) -> Editor | None:
        return (self.views[self.active].currentWidget()
                or self.views[1 - self.active].currentWidget())

    def documents(self) -> list[Editor]:
        """One editor per document, even when it is shown in both views."""
        unique: dict[int, Editor] = {}
        for editor in self.editors():
            unique.setdefault(id(editor.state), editor)
        return list(unique.values())

    def views_of(self, editor: Editor) -> list[Editor]:
        return [e for e in self.editors() if e.state is editor.state]

    def _view_of(self, editor: Editor) -> int:
        return 0 if self.views[0].indexOf(editor) >= 0 else 1

    def _create_editor(self, source: Editor | None = None) -> Editor:
        editor = Editor(source=source)
        editor.apply_theme(self.dark)
        editor.zoomTo(self.zoom)
        editor.release_shortcuts(self._shortcuts)
        editor.setWrapMode(QsciScintilla.WrapMode.WrapWord if self.wrap_action.isChecked()
                           else QsciScintilla.WrapMode.WrapNone)
        self._show_symbols(editor, self.symbols_action.isChecked())
        editor.stateChanged.connect(lambda e=editor: self._editor_changed(e))
        editor.cursorMoved.connect(self._update_status)
        editor.textChanged.connect(lambda e=editor: self._text_changed(e))
        editor.filesDropped.connect(self.open_paths)
        self.tools.attach_view(editor)
        return editor

    def _add(self, editor: Editor, view: int) -> None:
        tabs = self.views[view]
        tabs.show()
        tabs.addTab(editor, editor.title)
        self._editor_changed(editor)
        tabs.setCurrentWidget(editor)
        self.active = view
        editor.setFocus()

    def show_editor(self, editor: Editor) -> None:
        self.active = self._view_of(editor)
        self.views[self.active].setCurrentWidget(editor)
        editor.setFocus()

    def new_document(self, view: int | None = None) -> Editor:
        used = {e.untitled_number for e in self.documents() if e.path is None}
        editor = self._create_editor()
        editor.untitled_number = next(n for n in range(1, len(used) + 2) if n not in used)
        editor.set_eol("CRLF")
        self._add(editor, self.active if view is None else view)
        return editor

    def find_open(self, path: str) -> Editor | None:
        wanted = os.path.normcase(os.path.realpath(path))
        return next((e for e in self.editors()
                     if e.path and os.path.normcase(os.path.realpath(e.path)) == wanted), None)

    def open_paths(self, paths: list[str]) -> None:
        for path in paths:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        path = os.path.abspath(path)
        existing = self.find_open(path)
        if existing:
            self.show_editor(existing)
            return
        if os.path.isdir(path):
            self.statusBar().showMessage("Folders cannot be opened as documents.", 4000)
            return
        create = not os.path.exists(path)
        if create and not self._ask(f"{path}\n\ndoes not exist. Create it?"):
            return
        editor = self._create_editor()
        try:
            if create:
                textio.write_atomic(path, b"")
            self._load(editor, path, textio.read_bytes(path))
        except (OSError, ValueError) as error:
            editor.deleteLater()
            QMessageBox.warning(self, APP_NAME, f"Could not open {path}\n\n{error}")
            return
        only = self.editors()
        replace = (len(only) == 1 and only[0].is_blank_untitled and not only[0].dirty)
        self._add(editor, self.active)
        if replace:
            self._remove(only[0])
        if path in self.recent:
            self.recent.remove(path)
        if editor.is_large:
            self.statusBar().showMessage(
                "Large file: highlighting, map and autocomplete are off.", 6000)
        self.snapshot()

    def _load(self, editor: Editor, path: str, data: bytes, encoding: str | None = None) -> None:
        """Fill an editor from file bytes. Raises ValueError if they cannot be decoded."""
        text, editor.encoding = textio.decode(data, encoding)
        editor.path = path
        editor.set_eol(*textio.detect_eol(text))
        use_tabs, width = textio.detect_indent(text)
        editor.setIndentationsUseTabs(use_tabs)
        editor.setTabWidth(width)
        editor.set_content(text)
        editor.set_language(languages.detect(path, text[:200].split("\n", 1)[0]))
        editor.disk_stamp = editor.seen_stamp = textio.stamp(path)
        editor.disk_hash = textio.digest(data)
        self._sync_views(editor)

    def _sync_views(self, editor: Editor) -> None:
        """Give the other view of this document the same language and colours."""
        for other in self.views_of(editor):
            if other is not editor:
                other.apply_theme(self.dark)
                other.set_eol(editor.eol, editor.eol_mixed)

    def remember_version(self, path: str, data: bytes) -> None:
        self.tools.remember(path, data)

    def reload_editor(self, editor: Editor) -> None:
        """Read the file again, without asking. Raises OSError or ValueError."""
        line = editor.getCursorPosition()[0]
        self._load(editor, editor.path, textio.read_bytes(editor.path), editor.encoding)
        editor.go_to_line(line)
        self._editor_changed(editor)

    def save(self, editor: Editor | None = None) -> bool:
        editor = editor or self.current_editor()
        if editor.path is None:
            return self.save_as(editor)
        return self._write(editor, editor.path)

    def save_as(self, editor: Editor | None = None) -> bool:
        editor = editor or self.current_editor()
        self.show_editor(editor)
        suggested = editor.path or os.path.join(self._start_folder(), editor.title + ".txt")
        path, _ = QFileDialog.getSaveFileName(self, "Save As", suggested, "All files (*.*)")
        if not path:
            return False
        path = os.path.abspath(path)
        other = self.find_open(path)
        if other and other is not editor:
            QMessageBox.warning(self, APP_NAME,
                                "That file is open in another tab. Close that tab first.")
            return False
        return self._write(editor, path)

    def _write(self, editor: Editor, path: str) -> bool:
        try:
            if editor.path and os.path.normcase(path) == os.path.normcase(editor.path):
                current = textio.stamp(path)
                if (current is not None and current != editor.disk_stamp
                        and textio.digest(textio.read_bytes(path)) != editor.disk_hash
                        and not self._ask(f"{path}\n\nwas changed by another program. "
                                          "Overwrite it with your version?", default=False)):
                    return False
            try:
                data = textio.encode(editor.text(), editor.encoding)
            except UnicodeEncodeError:
                label = textio.ENCODINGS[editor.encoding][0]
                if not self._ask(f"Some characters cannot be stored as {label}.\n\n"
                                 "Save as UTF-8 instead?"):
                    return False
                editor.encoding = "utf-8"
                data = textio.encode(editor.text(), editor.encoding)
            if os.path.isfile(path) and os.path.getsize(path) <= 5 * 1024 * 1024:
                self.remember_version(path, textio.read_bytes(path))
            textio.write_atomic(path, data)
        except OSError as error:
            QMessageBox.warning(self, APP_NAME, f"Could not save {path}\n\n{error}")
            return False
        renamed = editor.path != path
        editor.path = path
        editor.disk_stamp = editor.seen_stamp = textio.stamp(path)
        editor.disk_hash = textio.digest(data)
        editor.eol_mixed = textio.detect_eol(editor.text())[1]
        editor.backup_revision = -1
        self.remember_version(path, data)
        if renamed:
            editor.set_language(languages.detect(path, editor.text(0)))
            self._sync_views(editor)
            self.function_list.schedule()
        editor.mark_saved()
        for view in self.views_of(editor):
            self._editor_changed(view)
        if editor.state is self.current_editor().state:
            self.tools.current_changed(self.current_editor())
        else:
            self.tools.intel.update(editor)
        self.settings["folder"] = os.path.dirname(path)
        self.snapshot()
        return True

    def save_all(self) -> None:
        for editor in self.documents():
            if editor.dirty and not editor.is_blank_untitled and not self.save(editor):
                return

    def reload(self, encoding: str | None = None) -> None:
        editor = self.current_editor()
        if editor.path is None:
            self.statusBar().showMessage("This document has not been saved yet.", 4000)
            return
        if editor.dirty and not self._ask("Discard your unsaved changes and reload?",
                                          default=False):
            return
        line = editor.getCursorPosition()[0]
        try:
            self._load(editor, editor.path, textio.read_bytes(editor.path), encoding)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, APP_NAME, f"Could not reload the file.\n\n{error}")
            return
        editor.go_to_line(line)
        self._editor_changed(editor)

    def close_editor(self, editor: Editor | None = None) -> bool:
        editor = editor or self.current_editor()
        if len(self.views_of(editor)) > 1:   # the document stays open in the other view
            self._remove(editor)
            self.snapshot()
            return True
        if editor.dirty and not editor.is_blank_untitled:
            self.show_editor(editor)
            answer = QMessageBox.question(
                self, APP_NAME, f"Save changes to {editor.title}?",
                _Button.Save | _Button.Discard | _Button.Cancel, _Button.Save)
            if answer == _Button.Cancel or (answer == _Button.Save and not self.save(editor)):
                return False
        if editor.path:
            self.closed.append(editor.path)
            if editor.path in self.recent:
                self.recent.remove(editor.path)
            self.recent = [editor.path] + self.recent[:14]
        self._remove(editor)
        if not self.editors():
            self.new_document(0)
        self.snapshot()
        return True

    def _remove(self, editor: Editor) -> None:
        if editor is self.recording_in:
            self.stop_recording()
        siblings = [e for e in self.views_of(editor) if e is not editor]
        self.tools.intel.completion_editor = None
        if siblings:
            self.tools.intel.update(siblings[0])
        else:
            self.tools.intel.close(editor)
        tabs = self.views[self._view_of(editor)]
        tabs.removeTab(tabs.indexOf(editor))
        editor.hide()
        editor.deleteLater()
        self._tidy_views()

    def _tidy_views(self) -> None:
        """The second view exists only while it has documents."""
        if not self.views[0].count() and self.views[1].count():
            for editor in self.views[1].editors():
                self.views[1].removeTab(self.views[1].indexOf(editor))
                self.views[0].addTab(editor, editor.title)
                self._editor_changed(editor)
        if not self.views[1].count():
            self.views[1].hide()
            self.active = 0
        elif not self.views[self.active].count():
            self.active = 1 - self.active
        self._current_changed()

    def close_all(self, keep: Editor | None = None) -> None:
        for editor in self.editors():
            if keep is not None and editor.state is keep.state:
                continue
            if not self.close_editor(editor):
                return

    def reopen_closed(self) -> None:
        while self.closed:
            path = self.closed.pop()
            if os.path.exists(path) and not self.find_open(path):
                self.open_path(path)
                return

    def move_to_other_view(self, editor: Editor | None = None) -> None:
        editor = editor or self.current_editor()
        if len(self.editors()) < 2:
            self.statusBar().showMessage("Open a second document to split the view.", 4000)
            return
        source = self._view_of(editor)
        target = 1 - source
        twin = next((e for e in self.views[target].editors() if e.state is editor.state), None)
        if twin is not None:
            self._remove(editor)
            self.show_editor(twin)
            return
        self.views[source].removeTab(self.views[source].indexOf(editor))
        self._add(editor, target)
        self._tidy_views()
        self._balance_views()
        self.show_editor(editor)

    def _balance_views(self) -> None:
        if self.views[1].isVisible():
            half = self.splitter.width() // 2
            self.splitter.setSizes([half, half])

    def clone_to_other_view(self, editor: Editor | None = None) -> None:
        """Show the same document in both views, sharing text, undo and saved state."""
        editor = editor or self.current_editor()
        target = 1 - self._view_of(editor)
        twin = next((e for e in self.views[target].editors() if e.state is editor.state), None)
        if twin is None:
            twin = self._create_editor(source=editor)
            twin.setIndentationsUseTabs(editor.indentationsUseTabs())
            twin.setTabWidth(editor.tabWidth())
            twin.set_eol(editor.eol, editor.eol_mixed)
            twin.apply_theme(self.dark)
            self._add(twin, target)
            self._balance_views()
        self.show_editor(twin)

    def check_external(self) -> None:
        """Notice when the current file was changed or removed by another program."""
        editor = self.current_editor()
        if self._checking or self._restoring or editor is None or editor.path is None:
            return
        current = textio.stamp(editor.path)
        if current == editor.seen_stamp:
            return
        self._checking = True
        try:
            if current is None:
                editor.seen_stamp = None
                editor.forced_dirty = True
                self._editor_changed(editor)
                QMessageBox.information(
                    self, APP_NAME, f"{editor.path}\n\nwas deleted or moved. "
                    "The text is still here; save it to keep it.")
                return
            data = textio.read_bytes(editor.path)
            editor.seen_stamp = current
            if textio.digest(data) == editor.disk_hash:
                editor.disk_stamp = current
                return
            warning = " Your unsaved changes will be lost." if editor.dirty else ""
            if self._ask(f"{editor.path}\n\nwas changed by another program. Reload it?{warning}",
                         default=not editor.dirty):
                line = editor.getCursorPosition()[0]
                self._load(editor, editor.path, data, editor.encoding)
                editor.go_to_line(line)
            else:
                editor.forced_dirty = True
            self._editor_changed(editor)
        except (OSError, ValueError) as error:
            self.statusBar().showMessage(f"Could not check {editor.title}: {error}", 6000)
        finally:
            self._checking = False

    # ================================================================== session
    def snapshot(self) -> bool:
        """Back up unsaved text and record the open tabs. False if that failed."""
        if self._restoring:
            return True
        try:
            for editor in self.documents():
                if not editor.dirty:
                    editor.backup_revision = -1
                elif editor.backup_revision != editor.revision:
                    self.store.write_backup(editor.doc_id, editor.text())
                    editor.backup_revision = editor.revision
            described: set[int] = set()
            views = []
            for view in self.views:
                docs = []
                for editor in view.editors():
                    if id(editor.state) in described:
                        docs.append({"clone": editor.doc_id,
                                     "line": editor.getCursorPosition()[0],
                                     "first_line": editor.firstVisibleLine()})
                    else:
                        described.add(id(editor.state))
                        docs.append(self._describe(editor))
                views.append({"current": view.currentIndex(), "docs": docs})
            self.store.save_session(
                {"version": 1, "active_view": self.active, "views": views})
        except OSError as error:
            self.statusBar().showMessage(f"Could not back up unsaved work: {error}", 8000)
            return False
        return True

    def _describe(self, editor: Editor) -> dict:
        line, index = editor.getCursorPosition()
        return {
            "id": editor.doc_id, "path": editor.path, "untitled": editor.untitled_number,
            "encoding": editor.encoding, "eol": editor.eol, "language": editor.language,
            "dirty": editor.dirty, "line": line, "index": index,
            "first_line": editor.firstVisibleLine(), "bookmarks": editor.bookmarks(),
            "stamp": editor.disk_stamp, "hash": editor.disk_hash,
            "use_tabs": editor.indentationsUseTabs(), "tab_width": editor.tabWidth(),
        }

    def _restore_session(self) -> None:
        session = self.store.load_session()
        failures: list[str] = []
        views = (session or {}).get("views", [])
        restored: dict[str, Editor] = {}
        for number, view in enumerate(views[:2]):
            current = None
            for index, doc in enumerate(view.get("docs", [])):
                try:
                    if "clone" in doc:
                        source = restored.get(doc["clone"])
                        if source is None:
                            continue
                        editor = self._create_editor(source=source)
                        editor.set_eol(source.eol, source.eol_mixed)
                        editor.apply_theme(self.dark)
                    else:
                        editor = self._restore_document(doc)
                        restored[doc["id"]] = editor
                except (OSError, ValueError, KeyError, TypeError) as error:
                    name = doc.get("path") or f"new {doc.get('untitled')}"
                    detail = f"{name}: {error}"
                    if doc.get("dirty"):
                        detail += f"\n  backup: {self.store.backup_path(str(doc.get('id')))}"
                    failures.append(detail)
                    continue
                self._add(editor, number)
                editor.setCursorPosition(doc.get("line", 0), doc.get("index", 0))
                editor.setFirstVisibleLine(doc.get("first_line", 0))
                if index == view.get("current"):
                    current = editor
            if current:
                self.views[number].setCurrentWidget(current)
        if not self.editors():
            self.active = 0
            self.new_document(0)
        self._tidy_views()
        if session and session.get("active_view") == 1 and self.views[1].count():
            self.active = 1
        for message in (self.store.warning,
                        "Some tabs could not be restored:\n\n" + "\n".join(failures)
                        if failures else None):
            if message:
                QTimer.singleShot(0, lambda m=message: QMessageBox.warning(self, APP_NAME, m))

    def _restore_document(self, doc: dict) -> Editor:
        editor = self._create_editor()
        path = doc.get("path")
        if doc.get("dirty"):
            text = self.store.read_backup(doc["id"])
            editor.path = path
            if "\n" in text or "\r" in text:
                editor.set_eol(*textio.detect_eol(text))
            else:
                editor.set_eol(doc.get("eol", "CRLF"))
            editor.set_content(text)
            editor.forced_dirty = True
            editor.disk_stamp = editor.seen_stamp = doc.get("stamp")
            editor.disk_hash = doc.get("hash")
            editor.encoding = doc.get("encoding", "utf-8")
            editor.doc_id = doc["id"]
            editor.backup_revision = editor.revision
            self.store.adopt(editor.doc_id)
        elif path:
            data = textio.read_bytes(path)
            try:
                self._load(editor, path, data, doc.get("encoding"))
            except UnicodeDecodeError:
                self._load(editor, path, data)
        else:
            editor.set_eol(doc.get("eol", "CRLF"))
        editor.untitled_number = doc.get("untitled", 0)
        editor.set_language(doc.get("language", languages.PLAIN))
        editor.setIndentationsUseTabs(doc.get("use_tabs", False))
        editor.setTabWidth(doc.get("tab_width", 4))
        for line in doc.get("bookmarks", []):
            editor.toggle_bookmark(line)
        return editor

    def _restore_window(self) -> None:
        for key, restore in (("geometry", self.restoreGeometry), ("state", self.restoreState)):
            value = self.settings.get(key)
            if value:
                restore(QByteArray(base64.b64decode(value)))
        if "state" not in self.settings:
            self.resizeDocks([self.map_dock, self.function_dock], [100, 230],
                             Qt.Orientation.Horizontal)

    def _save_settings(self) -> None:
        self.settings.update(
            dark=self.dark, zoom=self.zoom, recent=self.recent, macro=self.macro_text,
            wrap=self.wrap_action.isChecked(), symbols=self.symbols_action.isChecked(),
            intelligence=self.tools.intel.enabled,
            geometry=base64.b64encode(bytes(self.saveGeometry())).decode(),
            state=base64.b64encode(bytes(self.saveState())).decode())
        try:
            self.store.save_settings(self.settings)
        except OSError:
            pass  # preferences only; documents are covered by snapshot()

    def closeEvent(self, event) -> None:
        self.stop_recording()
        if not self.snapshot():
            # Backups cannot be written, so fall back to asking about each document.
            for editor in self.documents():
                if editor.dirty and not self.close_editor(editor):
                    event.ignore()
                    return
        self._save_settings()
        self.results.cancel(wait=True)
        self.tools.shutdown()
        self.find_dialog.close()
        event.accept()

    # ================================================================== actions
    def _action(self, menu: QMenu, text: str, slot, shortcut: str | list[str] | None = None,
                icon_name: str | None = None, checkable: bool = False,
                hint: str = "") -> QAction:
        # "hint" shows a key the editor handles itself, so no shortcut is bound.
        action = QAction(f"{text}\t{hint}" if hint else text, self)
        action.setCheckable(checkable)
        if shortcut:
            keys = [QKeySequence(k) for k in ([shortcut] if isinstance(shortcut, str)
                                              else shortcut)]
            action.setShortcuts(keys)
            self._shortcuts.extend(keys)
            hint = keys[0].toString()
        plain = text.replace("&", "").rstrip(".")
        action.setToolTip(f"{plain} ({hint})" if hint else plain)
        if checkable:
            action.toggled.connect(slot)
        else:
            action.triggered.connect(lambda _=False: slot())
        if icon_name:
            self._icon_actions.append((action, icon_name))
        menu.addAction(action)
        self.addAction(action)
        return action

    def _on_editor(self, method: str, *args):
        return lambda: getattr(self.current_editor(), method)(*args)

    def _command(self, message: int):
        return lambda: self.current_editor().command(message)

    def _build_actions(self) -> None:
        bar = self.menuBar()
        s = QsciScintilla

        menu = bar.addMenu("&File")
        new = self._action(menu, "&New", self.new_document, "Ctrl+N", "new")
        opened = self._action(menu, "&Open...", self._open_dialog, "Ctrl+O", "open")
        self._action(menu, "Open Containing Folder", self._open_folder)
        self._action(menu, "Re&load from Disk", self.reload, "Ctrl+Shift+F5")
        self.recent_menu = menu.addMenu("Recent Files")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        menu.addSeparator()
        save = self._action(menu, "&Save", self.save, "Ctrl+S", "save")
        self._action(menu, "Save &As...", self.save_as, "Ctrl+Alt+S")
        save_all = self._action(menu, "Save All", self.save_all, "Ctrl+Shift+S", "save-all")
        menu.addSeparator()
        self._action(menu, "&Print...", self.tools.print_document, "Ctrl+P")
        menu.addSeparator()
        self._action(menu, "&Close", self.close_editor, ["Ctrl+W", "Ctrl+F4"])
        self._action(menu, "Close All", self.close_all, "Ctrl+Shift+W")
        self._action(menu, "Close All but Current",
                     lambda: self.close_all(keep=self.current_editor()))
        self._action(menu, "Restore Recently Closed File", self.reopen_closed, "Ctrl+Shift+T")
        menu.addSeparator()
        self._action(menu, "E&xit", self.close, hint="Alt+F4")

        menu = bar.addMenu("&Edit")
        undo = self._action(menu, "&Undo", self._on_editor("undo"), icon_name="undo", hint="Ctrl+Z")
        redo = self._action(menu, "&Redo", self._on_editor("redo"), icon_name="redo", hint="Ctrl+Y")
        menu.addSeparator()
        cut = self._action(menu, "Cu&t", self._on_editor("cut"), icon_name="cut", hint="Ctrl+X")
        copy = self._action(menu, "&Copy", self._on_editor("copy"), icon_name="copy", hint="Ctrl+C")
        paste = self._action(menu, "&Paste", self._on_editor("paste"), icon_name="paste",
                             hint="Ctrl+V")
        self._action(menu, "Select All", self._on_editor("selectAll"), hint="Ctrl+A")
        menu.addSeparator()
        lines = menu.addMenu("Line Operations")
        self._action(lines, "Duplicate Line", self._command(s.SCI_SELECTIONDUPLICATE), "Ctrl+D")
        self._action(lines, "Delete Line", self._command(s.SCI_LINEDELETE), "Ctrl+L")
        self._action(lines, "Move Line Up", self._command(s.SCI_MOVESELECTEDLINESUP),
                     "Ctrl+Shift+Up")
        self._action(lines, "Move Line Down", self._command(s.SCI_MOVESELECTEDLINESDOWN),
                     "Ctrl+Shift+Down")
        self._action(lines, "Sort Lines", self._on_editor("sort_lines"))
        self._action(lines, "Trim Trailing Space", self._on_editor("trim_trailing_space"))
        cursors = menu.addMenu("Multiple Cursors")
        self._action(cursors, "Select Next Occurrence", lambda: self._multi_select(False),
                     "Ctrl+Alt+D")
        self._action(cursors, "Select All Occurrences", lambda: self._multi_select(True),
                     "Ctrl+Alt+A")
        cursors.addSeparator()
        cursors.addAction("Add a cursor: Ctrl+Click").setEnabled(False)
        cursors.addAction("Column selection: Alt+Drag or Alt+Shift+Arrows").setEnabled(False)
        self._action(menu, "Toggle Comment", self._toggle_comment, "Ctrl+Q")
        self._action(menu, "UPPERCASE", self._on_editor("change_case", True), "Ctrl+Shift+U")
        self._action(menu, "lowercase", self._on_editor("change_case", False), "Ctrl+U")
        menu.addSeparator()
        eol_menu = menu.addMenu("EOL Conversion")
        self.eol_group = QActionGroup(self)
        for key, label in _EOL_LABELS.items():
            action = self._action(eol_menu, label, lambda k=key: self._convert_eol(k))
            action.setCheckable(True)
            action.setData(key)
            self.eol_group.addAction(action)
        self.eol_menu = eol_menu

        menu = bar.addMenu("&Search")
        find = self._action(menu, "&Find...", lambda: self.find_dialog.open(FIND),
                            "Ctrl+F", "find")
        self._action(menu, "Find Next", lambda: self.find_dialog.find_next(), "F3")
        self._action(menu, "Find Previous",
                     lambda: self.find_dialog.find_next(backwards=True), "Shift+F3")
        replace = self._action(menu, "&Replace...", lambda: self.find_dialog.open(REPLACE),
                               "Ctrl+H", "replace")
        self._action(menu, "Find in Files...", lambda: self.find_dialog.open(FILES),
                     "Ctrl+Shift+F")
        self._action(menu, "Mark...", lambda: self.find_dialog.open(MARK), "Ctrl+M")
        self._action(menu, "&Go to Line...", self._go_to_line, "Ctrl+G")
        self._action(menu, "Go to Matching Brace", self._on_editor("moveToMatchingBrace"),
                     "Ctrl+B")
        menu.addSeparator()
        self._action(menu, "Toggle Bookmark", self._on_editor("toggle_bookmark"), "Ctrl+F2")
        self._action(menu, "Next Bookmark", self._on_editor("jump_bookmark"), "F2")
        self._action(menu, "Previous Bookmark", self._on_editor("jump_bookmark", True),
                     "Shift+F2")
        self._action(menu, "Clear All Bookmarks", self._on_editor("markerDeleteAll", 1))

        menu = bar.addMenu("&View")
        self.wrap_action = self._action(menu, "Word Wrap", self._set_wrap, icon_name="wrap",
                                        checkable=True)
        self.symbols_action = self._action(menu, "Show All Characters", self._set_symbols,
                                           icon_name="symbols", checkable=True)
        menu.addSeparator()
        zoom_in = self._action(menu, "Zoom In", lambda: self._set_zoom(self.zoom + 1),
                               ["Ctrl++", "Ctrl+="], "zoom-in")
        zoom_out = self._action(menu, "Zoom Out", lambda: self._set_zoom(self.zoom - 1),
                                "Ctrl+-", "zoom-out")
        self._action(menu, "Restore Default Zoom", lambda: self._set_zoom(0), "Ctrl+0")
        menu.addSeparator()
        self._action(menu, "Fold / Unfold All", self._on_editor("foldAll", False), "Alt+0")
        self._action(menu, "Unfold All", self._on_editor("clearFolds"), "Alt+Shift+0")
        self._action(menu, "Move to Other View", self.move_to_other_view, "Ctrl+Alt+M")
        self._action(menu, "Clone to Other View", self.clone_to_other_view, "Ctrl+Alt+K")
        menu.addSeparator()
        for dock in (self.function_dock, self.map_dock):
            menu.addAction(dock.toggleViewAction())
        dark = self._action(menu, "Dark Mode", lambda _: None, checkable=True)
        dark.setChecked(self.dark)
        dark.toggled.connect(self._set_dark)

        menu = bar.addMenu("E&ncoding")
        self.encoding_group = QActionGroup(self)
        for key, (label, _, _bom) in textio.ENCODINGS.items():
            action = self._action(menu, f"Convert to {label}",
                                  lambda k=key: self._convert_encoding(k))
            action.setCheckable(True)
            action.setData(key)
            self.encoding_group.addAction(action)
        menu.addSeparator()
        reopen = menu.addMenu("Reopen File With Encoding")
        for key, (label, _, _bom) in textio.ENCODINGS.items():
            self._action(reopen, label, lambda k=key: self.reload(k))
        self.encoding_menu = menu

        menu = bar.addMenu("&Language")
        self.language_group = QActionGroup(self)
        for name in languages.LANGUAGES:
            action = self._action(menu, name, lambda n=name: self._set_language(n))
            action.setCheckable(True)
            action.setData(name)
            self.language_group.addAction(action)
        self.language_menu = menu

        menu = bar.addMenu("Se&ttings")
        self.tabs_action = self._action(menu, "Indent with Tabs", lambda _: None, checkable=True)
        self.tabs_action.triggered.connect(
            lambda on: self.current_editor().setIndentationsUseTabs(on))
        width_menu = menu.addMenu("Indent Width")
        self.width_group = QActionGroup(self)
        for width in (2, 4, 8):
            action = self._action(width_menu, str(width),
                                  lambda w=width: self.current_editor().setTabWidth(w))
            action.setCheckable(True)
            action.setData(width)
            self.width_group.addAction(action)
        menu.aboutToShow.connect(self._sync_indent_menu)

        menu = bar.addMenu("&Macro")
        self.record_action = self._action(menu, "Start Recording", self.start_recording,
                                          "Ctrl+Shift+R", "record")
        self.stop_action = self._action(menu, "Stop Recording", self.stop_recording,
                                        icon_name="stop")
        self.play_action = self._action(menu, "Playback", self.play_macro,
                                        "Ctrl+Shift+P", "play")
        self._action(menu, "Run a Macro Multiple Times...", self._play_many)
        self._macro_buttons()

        tools_menu = QMenu("T&ools", self)
        bar.insertMenu(self.language_menu.menuAction(), tools_menu)
        compare_actions = self.tools.build_menu(tools_menu)

        self.window_menu = bar.addMenu("&Window")
        control = "Meta" if sys.platform == "darwin" else "Ctrl"   # Cmd+Tab is macOS's own
        self._action(self.window_menu, "Next Tab", lambda: self._step_tab(1), f"{control}+Tab")
        self._action(self.window_menu, "Previous Tab", lambda: self._step_tab(-1),
                     f"{control}+Shift+Tab")
        self.window_menu.addSeparator()
        self._window_entries: list[QAction] = []
        self.window_menu.aboutToShow.connect(self._fill_window_menu)

        menu = bar.addMenu("&?")
        self._action(menu, f"About {APP_NAME}", self._about, "F1")

        toolbar = QToolBar("Toolbar")
        toolbar.setObjectName("toolbar")
        toolbar.setMovable(False)
        for number, group in enumerate((
                (new, opened, save, save_all), (cut, copy, paste), (undo, redo),
                (find, replace), compare_actions, (zoom_in, zoom_out),
                (self.wrap_action, self.symbols_action),
                (self.record_action, self.stop_action, self.play_action))):
            if number:
                toolbar.addSeparator()
            toolbar.addActions(group)
        self.addToolBar(toolbar)
        self.wrap_action.setChecked(bool(self.settings.get("wrap", False)))
        self.symbols_action.setChecked(bool(self.settings.get("symbols", False)))

    def _build_status_bar(self) -> None:
        status = self.statusBar()
        self.length_label = QLabel()
        self.position_label = QLabel()
        self.problem_label = QLabel()
        self.language_button, self.eol_button, self.encoding_button = (
            self._status_button(m)
            for m in (self.language_menu, self.eol_menu, self.encoding_menu))
        status.addWidget(self.language_button)
        for widget in (self.problem_label, self.length_label, self.position_label,
                       self.eol_button, self.encoding_button):
            status.addPermanentWidget(widget)
        self.insert_label = QLabel()
        status.addPermanentWidget(self.insert_label)

    def _status_button(self, menu: QMenu) -> QToolButton:
        button = QToolButton()
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        return button

    # ================================================================== updates
    def _current_changed(self, *_) -> None:
        if not hasattr(self, "insert_label"):
            return
        editor = self.current_editor()
        if editor is not self.function_list.editor:
            self.function_list.set_editor(editor)
            self.document_map.set_editor(editor)
        self._update_title()
        self._update_status()
        self._update_checks()
        if editor is not None and not self._restoring:
            self.tools.current_changed(editor)
        QTimer.singleShot(0, self.check_external)

    def _focus_changed(self, _old, new) -> None:
        if isinstance(new, Editor):
            index = self._view_of(new)
            if index != self.active:
                self.active = index
                self._current_changed()

    def _editor_changed(self, editor: Editor) -> None:
        for view in self.views:
            for index, other in enumerate(view.editors()):
                if other.state is editor.state:
                    view.setTabText(index, other.title)
                    view.setTabIcon(index, icon("unsaved" if other.dirty else "saved"))
                    view.setTabToolTip(index, other.path or other.title)
        current = self.current_editor()
        if hasattr(self, "insert_label") and current and editor.state is current.state:
            self._update_title()
            self._update_status()
            self._update_checks()

    def _text_changed(self, editor: Editor) -> None:
        if editor is self.function_list.editor:
            self.function_list.schedule()
            self._update_status()

    def _update_title(self) -> None:
        editor = self.current_editor()
        if editor:
            star = "*" if editor.dirty else ""
            self.setWindowTitle(f"{star}{editor.path or editor.title} - {APP_NAME}")

    def _update_status(self) -> None:
        editor = self.current_editor()
        if editor is None or not hasattr(self, "insert_label"):
            return
        send = editor.SendScintilla
        position = send(QsciScintilla.SCI_GETCURRENTPOS)
        line = send(QsciScintilla.SCI_LINEFROMPOSITION, position)
        column = send(QsciScintilla.SCI_GETCOLUMN, position)
        cursors = send(QsciScintilla.SCI_GETSELECTIONS)
        selected = sum(
            send(QsciScintilla.SCI_COUNTCHARACTERS,
                 send(QsciScintilla.SCI_GETSELECTIONNSTART, n),
                 send(QsciScintilla.SCI_GETSELECTIONNEND, n)) for n in range(cursors))
        extra = f"    Sel : {selected}" if selected else ""
        if cursors > 1:
            extra += f"    Cursors : {cursors}"
        kind = editor.language
        self.language_button.setText(kind if kind == languages.PLAIN else f"{kind} file")
        self.length_label.setText(
            f"length : {editor.length_bytes():,}    lines : {editor.lines():,}")
        self.position_label.setText(f"Ln : {line + 1}    Col : {column + 1}{extra}")
        self.eol_button.setText(_EOL_LABELS[editor.eol] + (", mixed" if editor.eol_mixed else ""))
        self.encoding_button.setText(textio.ENCODINGS[editor.encoding][0])
        self.insert_label.setText("OVR" if send(QsciScintilla.SCI_GETOVERTYPE) else "INS")
        problems = self.tools.intel.problems(editor)
        errors = sum(1 for p in problems if p[2] == 1)
        parts = [f"{n} {word}{'s' if n != 1 else ''}"
                 for n, word in ((errors, "error"), (len(problems) - errors, "warning")) if n]
        self.problem_label.setText(", ".join(parts))
        self.problem_label.setVisible(bool(parts))

    def _update_checks(self) -> None:
        editor = self.current_editor()
        if editor is None:
            return
        for group, value in ((self.eol_group, editor.eol),
                             (self.encoding_group, editor.encoding),
                             (self.language_group, editor.language)):
            for action in group.actions():
                if action.data() == value:
                    action.setChecked(True)

    def _sync_indent_menu(self) -> None:
        editor = self.current_editor()
        self.tabs_action.setChecked(editor.indentationsUseTabs())
        for action in self.width_group.actions():
            action.setChecked(action.data() == editor.tabWidth())

    def _refresh_icons(self) -> None:
        colour = theme.colors(self.dark)["icon"]
        for action, name in self._icon_actions:
            action.setIcon(icon(name, colour))

    # ============================================================ menu handlers
    def _ask(self, question: str, default: bool = True) -> bool:
        answer = QMessageBox.question(self, APP_NAME, question, _Button.Yes | _Button.No,
                                      _Button.Yes if default else _Button.No)
        return answer == _Button.Yes

    def _start_folder(self) -> str:
        editor = self.current_editor()
        if editor and editor.path:
            return os.path.dirname(editor.path)
        return self.settings.get("folder") or os.path.expanduser("~")

    def _open_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", self._start_folder(),
                                                "All files (*.*)")
        if paths:
            self.settings["folder"] = os.path.dirname(paths[0])
        self.open_paths(paths)

    def _open_folder(self) -> None:
        editor = self.current_editor()
        if editor.path and os.path.isdir(os.path.dirname(editor.path)):
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(editor.path)))

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        for path in self.recent:
            self.recent_menu.addAction(path.replace("&", "&&"),
                                       lambda p=path: self.open_path(p))
        if self.recent:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear List", self.recent.clear)
        else:
            self.recent_menu.addAction("No recent files").setEnabled(False)

    def _fill_window_menu(self) -> None:
        for action in self._window_entries:
            self.window_menu.removeAction(action)
            action.deleteLater()
        self._window_entries = []
        for editor in self.documents():
            action = QAction((editor.path or editor.title).replace("&", "&&"), self,
                             checkable=True)
            action.setChecked(editor.state is self.current_editor().state)
            action.triggered.connect(lambda _=False, e=editor: self.show_editor(e))
            self.window_menu.addAction(action)
            self._window_entries.append(action)

    def _tab_menu(self, editor: Editor, position) -> None:
        menu = QMenu(self)
        menu.addAction("Close", lambda: self.close_editor(editor))
        menu.addAction("Close All but This", lambda: self.close_all(keep=editor))
        menu.addSeparator()
        menu.addAction("Save", lambda: self.save(editor))
        menu.addAction("Save As...", lambda: self.save_as(editor))
        menu.addSeparator()
        copy = menu.addAction("Copy Full Path",
                              lambda: QApplication.clipboard().setText(editor.path))
        copy.setEnabled(editor.path is not None)
        menu.addAction("Move to Other View", lambda: self.move_to_other_view(editor))
        menu.addAction("Clone to Other View", lambda: self.clone_to_other_view(editor))
        menu.exec(position)
        menu.deleteLater()

    def _step_tab(self, step: int) -> None:
        editors = self.editors()
        index = editors.index(self.current_editor())
        self.show_editor(editors[(index + step) % len(editors)])

    def _go_to_line(self) -> None:
        editor = self.current_editor()
        line, ok = QInputDialog.getInt(self, "Go to Line", f"Line (1 - {editor.lines()}):",
                                       editor.getCursorPosition()[0] + 1, 1, editor.lines())
        if ok:
            editor.go_to_line(line - 1)

    def _multi_select(self, every: bool) -> None:
        editor = self.current_editor()
        editor.SendScintilla(QsciScintilla.SCI_TARGETWHOLEDOCUMENT)
        editor.SendScintilla(QsciScintilla.SCI_SETSEARCHFLAGS,
                             QsciScintilla.SCFIND_MATCHCASE)
        if every:
            if not editor.hasSelectedText():
                editor.SendScintilla(QsciScintilla.SCI_MULTIPLESELECTADDNEXT)
                editor.SendScintilla(QsciScintilla.SCI_TARGETWHOLEDOCUMENT)
            editor.SendScintilla(QsciScintilla.SCI_MULTIPLESELECTADDEACH)
        else:
            editor.SendScintilla(QsciScintilla.SCI_MULTIPLESELECTADDNEXT)

    def _toggle_comment(self) -> None:
        if not self.current_editor().toggle_comment():
            self.statusBar().showMessage("This language has no comment syntax.", 4000)

    def _convert_eol(self, key: str) -> None:
        self.current_editor().convert_line_endings(key)
        self._update_status()

    def _convert_encoding(self, key: str) -> None:
        editor = self.current_editor()
        if key == editor.encoding:
            return
        try:
            textio.encode(editor.text(), key)
        except UnicodeEncodeError:
            QMessageBox.warning(
                self, APP_NAME, "This document has characters that "
                f"{textio.ENCODINGS[key][0]} cannot store, so it was not converted.")
            self._update_checks()
            return
        editor.encoding = key
        editor.forced_dirty = True
        editor.backup_revision = -1
        self._editor_changed(editor)

    def _set_language(self, name: str) -> None:
        editor = self.current_editor()
        editor.set_language(name)
        self._sync_views(editor)
        self.function_list.schedule()
        self.document_map.update()
        self.tools.intel.update(editor)
        self.tools.preview.schedule()
        self._update_status()

    def _set_wrap(self, on: bool) -> None:
        for editor in self.editors():
            editor.setWrapMode(QsciScintilla.WrapMode.WrapWord if on
                               else QsciScintilla.WrapMode.WrapNone)

    @staticmethod
    def _show_symbols(editor: Editor, on: bool) -> None:
        editor.setWhitespaceVisibility(QsciScintilla.WhitespaceVisibility.WsVisible if on
                                       else QsciScintilla.WhitespaceVisibility.WsInvisible)
        editor.setEolVisibility(on)

    def _set_symbols(self, on: bool) -> None:
        for editor in self.editors():
            self._show_symbols(editor, on)

    def _set_zoom(self, zoom: int) -> None:
        self.zoom = max(-8, min(zoom, 20))
        for editor in self.editors():
            editor.zoomTo(self.zoom)
            editor._fit_line_numbers()

    def _set_dark(self, dark: bool) -> None:
        self.dark = dark
        theme.apply_app_theme(QApplication.instance(), dark)
        for editor in self.editors():
            editor.apply_theme(dark)
        self._refresh_icons()
        self.document_map.update()
        self.tools.git.apply()
        self.tools.log.render()

    # macros ---------------------------------------------------------------
    def start_recording(self) -> None:
        if self.recorder:
            return
        self.recording_in = self.current_editor()
        self.recorder = QsciMacro(self.recording_in)
        self.recorder.startRecording()
        self._macro_buttons()
        self.statusBar().showMessage("Recording macro...")

    def stop_recording(self) -> None:
        if not self.recorder:
            return
        self.recorder.endRecording()
        self.macro_text = self.recorder.save()
        self.recorder.deleteLater()
        self.recorder = self.recording_in = None
        self._macro_buttons()
        self.statusBar().showMessage("Macro recorded.", 3000)

    def play_macro(self, times: int = 1) -> None:
        if self.recorder or not self.macro_text:
            return
        editor = self.current_editor()
        macro = QsciMacro(editor)
        if macro.load(self.macro_text):
            editor.beginUndoAction()
            for _ in range(times):
                macro.play()
            editor.endUndoAction()
        macro.deleteLater()

    def _play_many(self) -> None:
        if not self.macro_text:
            self.statusBar().showMessage("Record a macro first.", 4000)
            return
        times, ok = QInputDialog.getInt(self, "Run Macro", "Number of times:", 2, 1, 100_000)
        if ok:
            self.play_macro(times)

    def _macro_buttons(self) -> None:
        recording = self.recorder is not None
        self.record_action.setEnabled(not recording)
        self.stop_action.setEnabled(recording)
        self.play_action.setEnabled(not recording and bool(self.macro_text))

    def _about(self) -> None:
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br>Built with PyQt6 and QScintilla (GPL v3)."
            f"<br><br>Unsaved work is backed up in:<br>{self.store.root}")

    # ============================================================= drag and drop
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.open_paths([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
