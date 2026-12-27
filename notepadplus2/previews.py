"""Live preview panel: rendered Markdown, or CSV as a sortable table."""

from __future__ import annotations

import csv
import io
import os

from PyQt6.QtCore import QAbstractTableModel, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QTextDocument
from PyQt6.QtWidgets import (QCheckBox, QLabel, QStackedWidget, QTableView, QTextBrowser,
                             QVBoxLayout, QWidget)

SIZE_LIMIT = 5 * 1024 * 1024
MAX_ROWS = 100_000


class _SafeBrowser(QTextBrowser):
    """Loads only images that sit beside (or below) the document."""

    def __init__(self) -> None:
        super().__init__()
        self.folder: str | None = None
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._clicked)

    def loadResource(self, kind: int, url: QUrl):
        if self.folder and url.scheme() in ("", "file") and not url.host():
            name = url.toLocalFile() if url.isLocalFile() else url.path()
            if not name.startswith(("\\\\", "//")):
                path = os.path.realpath(os.path.join(self.folder, name))
                root = os.path.realpath(self.folder) + os.sep
                if path.startswith(root) and os.path.isfile(path):
                    return super().loadResource(kind, QUrl.fromLocalFile(path))
        return None

    def _clicked(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
        elif not url.scheme() and not url.path():
            self.scrollToAnchor(url.fragment())


def read_table(text: str, path: str | None) -> list[list[str]]:
    """Raises csv.Error for text that cannot be read as a table."""
    if path and path.lower().endswith(".tsv"):
        dialect: type[csv.Dialect] | str = "excel-tab"
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = "excel"
    csv.field_size_limit(SIZE_LIMIT)
    rows = []
    for row in csv.reader(io.StringIO(text, newline=""), dialect):
        rows.append(row)
        if len(rows) > MAX_ROWS:
            break
    return rows


def _sort_key(value: str):
    try:
        return 0, float(value.replace(",", "")), ""
    except ValueError:
        return 1, 0.0, value.lower()


class TableModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.header: list[str] = []
        self.original: list[list[str]] = []
        self.rows: list[list[str]] = []
        self.width = 0

    def load(self, rows: list[list[str]], has_header: bool) -> None:
        self.beginResetModel()
        self.header = rows[0] if has_header and rows else []
        self.original = rows[1:] if has_header else rows
        self.rows = list(self.original)
        self.width = max((len(r) for r in rows), default=0)
        self.endResetModel()

    def rowCount(self, parent=None) -> int:
        return len(self.rows)

    def columnCount(self, parent=None) -> int:
        return self.width

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            row = self.rows[index.row()]
            return row[index.column()] if index.column() < len(row) else ""
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and section < len(self.header):
            return self.header[section]
        return section + 1

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        self.layoutAboutToBeChanged.emit()
        if column < 0:
            self.rows = list(self.original)
        else:
            self.rows.sort(key=lambda r: _sort_key(r[column] if column < len(r) else ""),
                           reverse=order == Qt.SortOrder.DescendingOrder)
        self.layoutChanged.emit()


class PreviewPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.editor = None
        self.note = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.browser = _SafeBrowser()
        self.model = TableModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.header_box = QCheckBox("First row is a header", checked=True)
        self.header_box.toggled.connect(lambda _: self.refresh())
        csv_page = QWidget()
        column = QVBoxLayout(csv_page)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.header_box)
        column.addWidget(self.table)
        self.csv_page = csv_page
        self.stack = QStackedWidget()
        for page in (self.note, self.browser, csv_page):
            self.stack.addWidget(page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 0)
        layout.addWidget(self.stack)
        self.setMinimumWidth(260)
        self.timer = QTimer(self, singleShot=True, interval=350)
        self.timer.timeout.connect(self.refresh)

    def set_editor(self, editor) -> None:
        self.editor = editor
        self.table.setSortingEnabled(False)
        self.schedule()

    def schedule(self) -> None:
        if self.isVisible():
            self.timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.timer.start()

    def _say(self, message: str) -> None:
        self.note.setText(message)
        self.stack.setCurrentWidget(self.note)

    def refresh(self) -> None:
        editor = self.editor
        if editor is None or not self.isVisible():
            return
        if editor.language not in ("Markdown", "CSV"):
            self._say("Preview works with Markdown and CSV files.")
            return
        if editor.length_bytes() > SIZE_LIMIT:
            self._say("This file is too large to preview (limit 5 MB).")
            return
        if editor.language == "Markdown":
            self._markdown(editor)
        else:
            self._csv(editor)

    def _markdown(self, editor) -> None:
        bar = self.browser.verticalScrollBar()
        position = bar.value()
        self.browser.folder = os.path.dirname(editor.path) if editor.path else None
        feature = QTextDocument.MarkdownFeature
        document = self.browser.document()
        document.setDefaultStyleSheet("")
        document.setMarkdown(editor.text(),
                             feature.MarkdownDialectGitHub | feature.MarkdownNoHTML)
        bar.setValue(position)
        self.stack.setCurrentWidget(self.browser)

    def _csv(self, editor) -> None:
        try:
            rows = read_table(editor.text(), editor.path)
        except csv.Error as error:
            self._say(f"Could not read this as a table: {error}")
            return
        self.table.setSortingEnabled(False)
        self.model.load(rows[:MAX_ROWS], self.header_box.isChecked())
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.stack.setCurrentWidget(self.csv_page)
