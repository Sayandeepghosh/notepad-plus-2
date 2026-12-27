"""Matching light and dark themes for the window and the syntax colours."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPalette

ACCENT = "#faaa3c"  # the Notepad++ active-tab orange

LIGHT = dict(
    window="#f0f0f0", base="#ffffff", text="#1a1a1a", muted="#6b6b6b", border="#c9c9c9",
    hover="#dbe9f7", highlight="#0067c0", highlight_text="#ffffff", tab="#e2e2e2",
    margin="#e9e9e9", margin_text="#808080", fold="#f3f3f3", caret_line="#e8e8ff",
    selection="#c0c0c0", brace="#ffd27f", icon="#3c3c3c",
    comment="#008000", keyword="#0000ff", string="#808080", number="#ff8000",
    operator="#000080", preprocessor="#804000", tag="#0000ff", attribute="#c00000",
    function="#8000ff", type="#8000ff", added="#1a7f37", removed="#c0392b",
)

DARK = dict(
    window="#2b2b2b", base="#1f1f1f", text="#dcdcdc", muted="#9a9a9a", border="#474747",
    hover="#3a4654", highlight="#2f6da8", highlight_text="#ffffff", tab="#252525",
    margin="#2a2a2a", margin_text="#8a8a8a", fold="#262626", caret_line="#2c2c38",
    selection="#45566b", brace="#6b5320", icon="#d0d0d0",
    comment="#6a9f5b", keyword="#6fa8ff", string="#c9a27e", number="#f0a45d",
    operator="#b9c4e8", preprocessor="#c79a6b", tag="#6fa8ff", attribute="#e88a8a",
    function="#c4a0ff", type="#c4a0ff", added="#7cc47f", removed="#e8857a",
)

# First matching word in a lexer style's description picks its colour.
_STYLE_RULES = (
    ("comment", "comment"), ("removed", "removed"), ("deleted", "removed"),
    ("added", "added"), ("inserted", "added"), ("string", "string"),
    ("quoted", "string"), ("character", "string"), ("code", "string"),
    ("number", "number"), ("operator", "operator"), ("pre-processor", "preprocessor"),
    ("preprocessor", "preprocessor"), ("decorator", "preprocessor"),
    ("directive", "preprocessor"), ("attribute", "attribute"), ("property", "attribute"),
    ("key", "keyword"), ("tag", "tag"), ("selector", "tag"), ("header", "keyword"),
    ("class", "type"), ("function", "function"), ("variable", "attribute"),
    ("link", "function"),
)


def colors(dark: bool) -> dict[str, str]:
    return DARK if dark else LIGHT


def editor_font(size: int) -> QFont:
    families = QFontDatabase.families()
    preferred = ("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono", "Courier New")
    family = next((f for f in preferred if f in families), "Monospace")
    font = QFont(family, size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def style_lexer(lexer, dark: bool, font: QFont) -> None:
    palette = colors(dark)
    bold = QFont(font)
    bold.setBold(True)
    text, base = QColor(palette["text"]), QColor(palette["base"])
    lexer.setDefaultFont(font)
    lexer.setDefaultColor(text)
    lexer.setDefaultPaper(base)
    lexer.setFont(font)
    lexer.setColor(text)
    lexer.setPaper(base)
    for style in range(128):
        description = lexer.description(style).lower()
        if not description:
            continue
        for word, key in _STYLE_RULES:
            if word in description:
                lexer.setColor(QColor(palette[key]), style)
                if key == "keyword":
                    lexer.setFont(bold, style)
                break


def apply_app_theme(app, dark: bool) -> None:
    c = colors(dark)
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    palette = QPalette()
    role = QPalette.ColorRole
    for name, key in (
        (role.Window, "window"), (role.WindowText, "text"), (role.Base, "base"),
        (role.AlternateBase, "window"), (role.Text, "text"), (role.Button, "window"),
        (role.ButtonText, "text"), (role.ToolTipBase, "base"), (role.ToolTipText, "text"),
        (role.Highlight, "highlight"), (role.HighlightedText, "highlight_text"),
        (role.PlaceholderText, "muted"),
    ):
        palette.setColor(name, QColor(c[key]))
    for name in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, name, QColor(c["muted"]))
    app.setPalette(palette)
    app.setStyleSheet(f"""
        QMenuBar {{ background: {c['base']}; padding: 1px 2px; }}
        QMenuBar::item {{ padding: 4px 9px; background: transparent; }}
        QMenuBar::item:selected {{ background: {c['hover']}; }}
        QMenu {{ background: {c['base']}; border: 1px solid {c['border']}; padding: 3px; }}
        QMenu::item {{ padding: 4px 28px 4px 24px; }}
        QMenu::item:selected {{ background: {c['hover']}; color: {c['text']}; }}
        QMenu::item:disabled {{ color: {c['muted']}; }}
        QMenu::separator {{ height: 1px; background: {c['border']}; margin: 3px 6px; }}
        QToolBar {{ border: 0; border-top: 1px solid {c['border']};
                    border-bottom: 1px solid {c['border']}; padding: 3px 6px; spacing: 2px; }}
        QToolBar::separator {{ width: 1px; background: {c['border']}; margin: 4px 7px; }}
        QToolButton {{ border: 1px solid transparent; border-radius: 2px; padding: 4px; }}
        QToolButton:hover {{ background: {c['hover']}; border-color: {c['border']}; }}
        QToolButton:pressed, QToolButton:checked {{ background: {c['hover']};
                                                    border-color: {c['highlight']}; }}
        QTabWidget::pane {{ border: 0; }}
        QTabWidget QTabBar::tab {{ background: {c['tab']}; padding: 5px 10px 6px 8px;
            border: 0; border-right: 1px solid {c['border']}; border-top: 3px solid {c['tab']}; }}
        QTabWidget QTabBar::tab:selected {{ background: {c['base']};
                                            border-top: 3px solid {ACCENT}; }}
        QDockWidget::title {{ background: {c['window']}; padding: 5px 8px;
                              border-bottom: 1px solid {c['border']}; }}
        QStatusBar {{ border-top: 1px solid {c['border']}; }}
        QStatusBar::item {{ border: 0; border-left: 1px solid {c['border']}; }}
        QStatusBar QLabel {{ padding: 1px 12px; }}
        QStatusBar QToolButton {{ padding: 1px 12px; }}
        QSplitter::handle {{ background: {c['border']}; }}
    """)
