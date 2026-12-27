"""Git change markers: compares the editor with the last committed version."""

from __future__ import annotations

import difflib
import os
import shutil

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer

from . import textio
from .diffview import split_lines
from .editor import GIT_ADDED, GIT_CHANGED, GIT_DELETED, Editor

SIZE_LIMIT = 1024 * 1024


def line_changes(head: list[str], current: list[str]) -> list[tuple[int, int]]:
    """Return (marker, zero-based line) pairs."""
    marks: list[tuple[int, int]] = []
    matcher = difflib.SequenceMatcher(None, head, current, autojunk=len(current) > 5000)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            marks += [(GIT_ADDED, j) for j in range(j1, j2)]
        elif tag == "replace":
            marks += [(GIT_CHANGED, j) for j in range(j1, j2)]
        elif tag == "delete":
            marks.append((GIT_DELETED, min(j1, max(0, len(current) - 1))))
    return marks


class GitMarks(QObject):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.git = shutil.which("git")
        self.editor: Editor | None = None
        self.head: dict[str, str | None] = {}   # path -> committed text, None if untracked
        self.running: set[str] = set()
        self.timer = QTimer(self, singleShot=True, interval=400)
        self.timer.timeout.connect(self.apply)

    def set_editor(self, editor: Editor | None) -> None:
        self.editor = editor
        self.refresh()

    def schedule(self) -> None:
        self.timer.start()

    def refresh(self) -> None:
        """Read the committed version again (after a save, commit or tab switch)."""
        editor = self.editor
        if not self.git or editor is None or not editor.path:
            self.apply()
            return
        path = editor.path
        folder = os.path.dirname(path)
        if path in self.running or not os.path.isdir(folder):
            return
        self.running.add(path)
        process = QProcess(self)
        process.setWorkingDirectory(folder)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("GIT_NO_LAZY_FETCH", "1")     # never contact a remote
        environment.insert("GIT_OPTIONAL_LOCKS", "0")
        process.setProcessEnvironment(environment)

        def finished(*_) -> None:
            self.running.discard(path)
            text = None
            if process.exitCode() == 0 and process.exitStatus() == QProcess.ExitStatus.NormalExit:
                try:
                    text = textio.decode(bytes(process.readAllStandardOutput()))[0]
                except ValueError:
                    pass
            self.head[path] = text
            process.deleteLater()
            self.apply()

        process.finished.connect(finished)
        process.errorOccurred.connect(lambda _: self.running.discard(path))
        # cat-file is plumbing: it runs no hooks, filters or diff drivers from the repository.
        process.start(self.git, ["-c", "core.fsmonitor=false", "cat-file", "blob",
                                 f"HEAD:./{os.path.basename(path)}"])

    def committed(self, editor: Editor) -> str | None:
        return self.head.get(editor.path) if editor.path else None

    def apply(self) -> None:
        editor = self.editor
        if editor is None:
            return
        for marker in (GIT_ADDED, GIT_CHANGED, GIT_DELETED):
            editor.markerDeleteAll(marker)
        head = self.committed(editor)
        if head is None or editor.length_bytes() > SIZE_LIMIT:
            return
        for marker, line in line_changes(split_lines(head), split_lines(editor.text())):
            editor.markerAdd(line, marker)
