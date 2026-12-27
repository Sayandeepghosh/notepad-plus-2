"""One of the two editor views: a row of document tabs."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import QTabWidget

from .editor import Editor


class EditorTabs(QTabWidget):
    newRequested = pyqtSignal()
    closeRequested = pyqtSignal(object)       # Editor
    menuRequested = pyqtSignal(object, object)  # Editor, global position

    def __init__(self) -> None:
        super().__init__()
        self.setDocumentMode(True)
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setElideMode(Qt.TextElideMode.ElideNone)
        self.setUsesScrollButtons(True)
        bar = self.tabBar()
        bar.setExpanding(False)
        bar.setDrawBase(False)
        bar.installEventFilter(self)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(self._context_menu)
        self.tabCloseRequested.connect(lambda i: self.closeRequested.emit(self.widget(i)))

    def editors(self) -> list[Editor]:
        return [self.widget(i) for i in range(self.count())]

    def eventFilter(self, obj, event) -> bool:
        if obj is self.tabBar():
            if (event.type() == QEvent.Type.MouseButtonRelease
                    and event.button() == Qt.MouseButton.MiddleButton):
                index = obj.tabAt(event.position().toPoint())
                if index >= 0:
                    self.closeRequested.emit(self.widget(index))
                    return True
            if (event.type() == QEvent.Type.MouseButtonDblClick
                    and obj.tabAt(event.position().toPoint()) < 0):
                self.newRequested.emit()
                return True
        return super().eventFilter(obj, event)

    def mouseDoubleClickEvent(self, event) -> None:
        # The empty strip to the right of the last tab belongs to the tab widget.
        if event.position().y() <= self.tabBar().height():
            self.newRequested.emit()

    def _context_menu(self, point) -> None:
        index = self.tabBar().tabAt(point)
        if index >= 0:
            self.menuRequested.emit(self.widget(index), self.tabBar().mapToGlobal(point))
