"""Toolbar and tab icons drawn as SVG, so they stay sharp at any display scale."""

from __future__ import annotations

from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

_PAGE = '<path d="M4 2h8l4 4v12H4zM12 2v4h4"/>'
_LENS = '<circle cx="8.5" cy="8.5" r="5.5"/><path d="M12.5 12.5L18 18" stroke-width="2.4"/>'
_DISK = ('<path d="M3 3h12l2 2v12H3z" fill="#5b8fd6" stroke="#24518f"/>'
         '<rect x="6" y="11" width="8" height="6" fill="#fff" stroke="#24518f"/>')

_SHAPES = {
    "new": _PAGE,
    "open": '<path d="M2 4h6l2 2h8v11H2z" fill="#f2cc6b" stroke="#8a6a17"/>',
    "save": _DISK,
    "save-all": ('<path d="M7 2h9l2 2v10h-3" stroke="#5b8fd6"/>'
                 '<path d="M2 6h10l2 2v10H2z" fill="#5b8fd6" stroke="#24518f"/>'),
    "cut": ('<circle cx="5" cy="15" r="2.5"/><circle cx="15" cy="15" r="2.5"/>'
            '<path d="M6.5 13L14 2M13.5 13L6 2"/>'),
    "copy": '<path d="M3 3h9v11H3z"/><path d="M8 7h9v11H8z"/>',
    "paste": ('<path d="M4 4h12v14H4z" fill="#d9b98a" stroke="#7a5a2b"/>'
              '<rect x="7" y="2" width="6" height="4" fill="#bbb" stroke="#555"/>'),
    "undo": '<path d="M7 4L3 8l4 4M3 8h9c7 0 7 9 0 9H9" stroke="#2e9d44" stroke-width="2"/>',
    "redo": '<path d="M13 4l4 4-4 4M17 8H8c-7 0-7 9 0 9h3" stroke="#2e9d44" stroke-width="2"/>',
    "find": _LENS,
    "replace": _LENS + '<path d="M11 17H3m3-3l-3 3 3 3" stroke="#d9731f"/>',
    "zoom-in": _LENS + '<path d="M6 8.5h5M8.5 6v5"/>',
    "zoom-out": _LENS + '<path d="M6 8.5h5"/>',
    "wrap": '<path d="M3 4h14M3 10h11c4 0 4 6 0 6h-4m3-3l-3 3 3 3M3 16h4"/>',
    "symbols": '<path d="M15 3H8a4 4 0 000 8h2M10 3v15M14 3v15"/>',
    "record": '<circle cx="10" cy="10" r="6" fill="#d43a2f" stroke="#8d1f17"/>',
    "stop": '<rect x="5" y="5" width="10" height="10" fill="#777" stroke="#444"/>',
    "play": '<path d="M5 3l12 7-12 7z" fill="#2e9d44" stroke="#1d5521"/>',
    "compare": '<path d="M3 3h6v14H3zM11 3h6v14h-6zM4.5 7h3M4.5 10h3M12.5 10h3M12.5 13h3"/>',
    "history": '<circle cx="10" cy="10" r="7.5"/><path d="M10 5.5V10l3.5 2"/>',
    "app": ('<rect x="1" y="1" width="18" height="18" rx="2" fill="#2e7d32" stroke="#1d5521"/>'
            '<path d="M4 10h6M7 7v6" stroke="#fff" stroke-width="1.8"/>'
            '<path d="M11.5 8c.5-1.8 4.5-1.8 4.5.4 0 1.4-2 2.6-4.5 4.6H16" '
            'stroke="#faaa3c" stroke-width="1.6"/>'),
    "saved": '<rect x="3" y="3" width="14" height="14" fill="#5b8fd6" stroke="#24518f"/>',
    "unsaved": '<rect x="3" y="3" width="14" height="14" fill="#d9534a" stroke="#8d1f17"/>',
}


def icon(name: str, color: str = "#3c3c3c") -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none" '
           f'stroke="{color}" stroke-width="1.4" stroke-linejoin="round">{_SHAPES[name]}</svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    result = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        result.addPixmap(pixmap)
    return result
