"""One open document: a Scintilla editor plus the file state that goes with it."""

from __future__ import annotations

import os
import re
import uuid

from PyQt6.Qsci import QsciScintilla
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence

from . import languages, theme

LARGE_FILE_BYTES = 10 * 1024 * 1024

# markers
BOOKMARK = 1
GIT_ADDED, GIT_CHANGED, GIT_DELETED = 2, 3, 4
PROBLEM_ERROR, PROBLEM_WARNING = 5, 6
_GIT_MASK = 1 << GIT_ADDED | 1 << GIT_CHANGED | 1 << GIT_DELETED
_SYMBOL_MASK = 1 << BOOKMARK | 1 << PROBLEM_ERROR | 1 << PROBLEM_WARNING

# indicators
MARK_INDICATOR, ERROR_INDICATOR, WARNING_INDICATOR = 9, 10, 11

_EOL_MODES = {
    "CRLF": QsciScintilla.EolMode.EolWindows,
    "LF": QsciScintilla.EolMode.EolUnix,
    "CR": QsciScintilla.EolMode.EolMac,
}
EOL_TEXT = {"CRLF": "\r\n", "LF": "\n", "CR": "\r"}


class DocState:
    """What belongs to the document, shared by every view showing it."""

    def __init__(self) -> None:
        self.doc_id = uuid.uuid4().hex
        self.path: str | None = None
        self.untitled_number = 0
        self.encoding = "utf-8"
        self.eol = "CRLF"
        self.eol_mixed = False
        self.language = languages.PLAIN
        self.disk_stamp: list[int] | None = None   # state of the file our text is based on
        self.disk_hash: str | None = None
        self.seen_stamp: list[int] | None = None   # last state the user was told about
        self.forced_dirty = False                  # unsaved, although Scintilla says otherwise
        self.revision = 0
        self.backup_revision = -1


def _shared(name: str) -> property:
    return property(lambda self: getattr(self.state, name),
                    lambda self, value: setattr(self.state, name, value))


class Editor(QsciScintilla):
    stateChanged = pyqtSignal()      # dirty flag, path, encoding or similar changed
    cursorMoved = pyqtSignal()       # caret, selection or insert mode changed
    filesDropped = pyqtSignal(list)

    doc_id = _shared("doc_id")
    path = _shared("path")
    untitled_number = _shared("untitled_number")
    encoding = _shared("encoding")
    eol = _shared("eol")
    eol_mixed = _shared("eol_mixed")
    language = _shared("language")
    disk_stamp = _shared("disk_stamp")
    disk_hash = _shared("disk_hash")
    seen_stamp = _shared("seen_stamp")
    forced_dirty = _shared("forced_dirty")
    revision = _shared("revision")
    backup_revision = _shared("backup_revision")

    def __init__(self, parent=None, source: "Editor | None" = None) -> None:
        super().__init__(parent)
        self.state = source.state if source else DocState()
        self.dark = False
        self.word_completion = True   # off while a language server completes

        self.setUtf8(True)
        if source is not None:
            self.setDocument(source.document())
        self.setAutoIndent(True)
        self.setBackspaceUnindents(True)
        self.setIndentationsUseTabs(False)
        self.setTabWidth(4)
        self.setBraceMatching(QsciScintilla.BraceMatch.SloppyBraceMatch)
        self.setCaretLineVisible(True)
        self.setCaretWidth(2)
        self.setFrameShape(QsciScintilla.Shape.NoFrame)

        send = self.SendScintilla
        send(QsciScintilla.SCI_SETMULTIPLESELECTION, True)
        send(QsciScintilla.SCI_SETADDITIONALSELECTIONTYPING, True)
        send(QsciScintilla.SCI_SETMULTIPASTE, QsciScintilla.SC_MULTIPASTE_EACH)
        send(QsciScintilla.SCI_SETVIRTUALSPACEOPTIONS, QsciScintilla.SCVS_RECTANGULARSELECTION)
        send(QsciScintilla.SCI_SETSCROLLWIDTH, 1)
        send(QsciScintilla.SCI_SETSCROLLWIDTHTRACKING, True)

        self.setMarginType(0, QsciScintilla.MarginType.NumberMargin)
        self.setMarginType(1, QsciScintilla.MarginType.SymbolMargin)
        self.setMarginWidth(1, 14)
        self.setMarginSensitivity(1, True)
        self.markerDefine(QsciScintilla.MarkerSymbol.Circle, BOOKMARK)
        self.setMarginType(3, QsciScintilla.MarginType.SymbolMargin)
        self.setMarginWidth(3, 4)
        for marker in (GIT_ADDED, GIT_CHANGED, GIT_DELETED):
            self.markerDefine(QsciScintilla.MarkerSymbol.FullRectangle, marker)
        self.markerDefine(QsciScintilla.MarkerSymbol.SmallRectangle, PROBLEM_ERROR)
        self.markerDefine(QsciScintilla.MarkerSymbol.SmallRectangle, PROBLEM_WARNING)
        self.setMarginMarkerMask(0, 0)
        self.setMarginMarkerMask(1, _SYMBOL_MASK)
        self.setMarginMarkerMask(3, _GIT_MASK)
        self.marginClicked.connect(self._margin_clicked)
        for indicator, style, colour in (
                (MARK_INDICATOR, QsciScintilla.INDIC_ROUNDBOX, "#e0245e"),
                (ERROR_INDICATOR, QsciScintilla.INDIC_SQUIGGLE, "#e53935"),
                (WARNING_INDICATOR, QsciScintilla.INDIC_SQUIGGLE, "#e69100")):
            send(QsciScintilla.SCI_INDICSETSTYLE, indicator, style)
            send(QsciScintilla.SCI_INDICSETFORE, indicator, QColor(colour))
        send(QsciScintilla.SCI_INDICSETALPHA, MARK_INDICATOR, 80)
        send(QsciScintilla.SCI_SETMOUSEDWELLTIME, 500)

        self.textChanged.connect(self._text_changed)
        self.linesChanged.connect(self._fit_line_numbers)
        self.modificationChanged.connect(lambda _: self.stateChanged.emit())
        self.cursorPositionChanged.connect(lambda *_: self.cursorMoved.emit())
        self.selectionChanged.connect(self.cursorMoved.emit)
        self.apply_theme(False)

    # state ----------------------------------------------------------------
    @property
    def dirty(self) -> bool:
        return self.forced_dirty or self.isModified()

    @property
    def title(self) -> str:
        return os.path.basename(self.path) if self.path else f"new {self.untitled_number}"

    @property
    def is_large(self) -> bool:
        return self.length_bytes() > LARGE_FILE_BYTES

    @property
    def is_blank_untitled(self) -> bool:
        return self.path is None and self.length_bytes() == 0

    def length_bytes(self) -> int:
        return self.SendScintilla(QsciScintilla.SCI_GETLENGTH)

    def mark_saved(self) -> None:
        self.forced_dirty = False
        self.setModified(False)
        self.stateChanged.emit()

    def set_content(self, text: str) -> None:
        """Load text as the starting point: nothing to undo, not modified."""
        self.setText(text)
        self.SendScintilla(QsciScintilla.SCI_EMPTYUNDOBUFFER)
        self.setModified(False)
        self.forced_dirty = False
        self._fit_line_numbers()

    def set_eol(self, eol: str, mixed: bool = False) -> None:
        self.eol, self.eol_mixed = eol, mixed
        self.setEolMode(_EOL_MODES[eol])

    def convert_line_endings(self, eol: str) -> None:
        text = self.text()
        wanted = EOL_TEXT[eol]
        self.splice(text, [(m.start(), m.end(), wanted)
                           for m in re.finditer(r"\r\n|\r|\n", text) if m.group() != wanted])
        self.set_eol(eol)
        self.stateChanged.emit()

    def splice(self, text: str, edits: list[tuple[int, int, str]]) -> None:
        """Apply (start, end, new) edits, ascending and not overlapping, to text().

        Scintilla's cost per modification grows with the file, so thousands of
        small edits take quadratic time. They are applied here as one.
        """
        if not edits:
            return
        first, last = edits[0][0], edits[-1][1]
        pieces, position = [], first
        for start, end, new in edits:
            pieces += (text[position:start], new)
            position = end
        data = "".join(pieces).encode("utf-8")
        begin = len(text[:first].encode("utf-8"))

        marks = self.bookmarks()
        line, index = self.getCursorPosition()
        top = self.firstVisibleLine()
        send = self.SendScintilla
        send(QsciScintilla.SCI_SETTARGETSTART, begin)
        send(QsciScintilla.SCI_SETTARGETEND, begin + len(text[first:last].encode("utf-8")))
        send(QsciScintilla.SCI_REPLACETARGET, len(data), data)
        self.markerDeleteAll(BOOKMARK)
        for mark in marks:
            self.markerAdd(min(mark, self.lines() - 1), BOOKMARK)
        self.setCursorPosition(line, index)
        self.setFirstVisibleLine(top)

    # appearance -----------------------------------------------------------
    def set_language(self, name: str) -> None:
        self.language = name if name in languages.LANGUAGES else languages.PLAIN
        self.apply_theme(self.dark)

    def apply_theme(self, dark: bool) -> None:
        self.dark = dark
        palette = theme.colors(dark)
        font = theme.editor_font(11)
        large = self.is_large
        factory = None if large else languages.LANGUAGES[self.language].lexer

        old = self.lexer()
        if factory is None:
            self.setLexer(None)
            self.setFont(font)
            self.setColor(QColor(palette["text"]))
            self.setPaper(QColor(palette["base"]))
            # STYLECLEARALL copies the default style to all others, so set that first.
            send = self.SendScintilla
            default = QsciScintilla.STYLE_DEFAULT
            send(QsciScintilla.SCI_STYLESETFORE, default, QColor(palette["text"]))
            send(QsciScintilla.SCI_STYLESETBACK, default, QColor(palette["base"]))
            send(QsciScintilla.SCI_STYLESETFONT, default, font.family().encode("utf-8"))
            send(QsciScintilla.SCI_STYLESETSIZE, default, font.pointSize())
            send(QsciScintilla.SCI_STYLECLEARALL)
        else:
            lexer = factory(self)
            theme.style_lexer(lexer, dark, font)
            self.setLexer(lexer)
        if old is not None:
            old.deleteLater()

        self.setFolding(
            QsciScintilla.FoldStyle.NoFoldStyle if factory is None
            else QsciScintilla.FoldStyle.BoxedTreeFoldStyle, 2)
        for marker in range(25, 32):  # Scintilla's fold markers: box fill, then lines
            self.SendScintilla(QsciScintilla.SCI_MARKERSETFORE, marker, QColor(palette["fold"]))
            self.SendScintilla(QsciScintilla.SCI_MARKERSETBACK, marker,
                               QColor(palette["margin_text"]))
        self.set_word_completion(self.word_completion)
        self.setAutoCompletionThreshold(3)
        for marker, colour in ((GIT_ADDED, palette["added"]), (GIT_CHANGED, "#e69100"),
                               (GIT_DELETED, palette["removed"]),
                               (PROBLEM_ERROR, "#e53935"), (PROBLEM_WARNING, "#e69100")):
            self.setMarkerBackgroundColor(QColor(colour), marker)
            self.setMarkerForegroundColor(QColor(colour), marker)

        self.setCaretForegroundColor(QColor(palette["text"]))
        self.setCaretLineBackgroundColor(QColor(palette["caret_line"]))
        self.setSelectionBackgroundColor(QColor(palette["selection"]))
        self.setSelectionForegroundColor(QColor(palette["text"]))
        self.setMatchedBraceBackgroundColor(QColor(palette["brace"]))
        self.setMatchedBraceForegroundColor(QColor(palette["text"]))
        self.setMarginsBackgroundColor(QColor(palette["margin"]))
        self.setMarginsForegroundColor(QColor(palette["margin_text"]))
        self.setMarginsFont(font)
        self.setFoldMarginColors(QColor(palette["fold"]), QColor(palette["fold"]))
        self.setIndentationGuidesForegroundColor(QColor(palette["border"]))
        self.setIndentationGuidesBackgroundColor(QColor(palette["base"]))
        self.setIndentationGuides(True)
        self.setMarkerBackgroundColor(QColor("#3b7dd8"), BOOKMARK)
        self.setMarkerForegroundColor(QColor("#24518f"), BOOKMARK)
        self._fit_line_numbers()

    def set_word_completion(self, on: bool) -> None:
        self.word_completion = on
        self.setAutoCompletionSource(
            QsciScintilla.AutoCompletionSource.AcsDocument if on and not self.is_large
            else QsciScintilla.AutoCompletionSource.AcsNone)

    # indicators -----------------------------------------------------------
    def fill_indicator(self, indicator: int, start: int, end: int) -> None:
        """Positions are Scintilla byte offsets."""
        self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, indicator)
        self.SendScintilla(QsciScintilla.SCI_INDICATORFILLRANGE, start, max(1, end - start))

    def clear_indicator(self, indicator: int) -> None:
        self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, indicator)
        self.SendScintilla(QsciScintilla.SCI_INDICATORCLEARRANGE, 0, self.length_bytes())

    def _fit_line_numbers(self) -> None:
        self.setMarginWidth(0, "0" * (len(str(max(self.lines(), 100))) + 1))

    def _text_changed(self) -> None:
        self.revision += 1

    # bookmarks ------------------------------------------------------------
    def toggle_bookmark(self, line: int | None = None) -> None:
        if line is None:
            line = self.getCursorPosition()[0]
        if self.markersAtLine(line) & (1 << BOOKMARK):
            self.markerDelete(line, BOOKMARK)
        else:
            self.markerAdd(line, BOOKMARK)

    def bookmarks(self) -> list[int]:
        lines, line = [], self.markerFindNext(0, 1 << BOOKMARK)
        while line >= 0:
            lines.append(line)
            line = self.markerFindNext(line + 1, 1 << BOOKMARK)
        return lines

    def jump_bookmark(self, backwards: bool = False) -> None:
        marks = self.bookmarks()
        if not marks:
            return
        current = self.getCursorPosition()[0]
        if backwards:
            line = next((m for m in reversed(marks) if m < current), marks[-1])
        else:
            line = next((m for m in marks if m > current), marks[0])
        self.go_to_line(line)

    def _margin_clicked(self, margin: int, line: int, _modifiers) -> None:
        if margin == 1:
            self.toggle_bookmark(line)

    # editing --------------------------------------------------------------
    def go_to_line(self, line: int) -> None:
        line = max(0, min(line, self.lines() - 1))
        self.ensureLineVisible(line)
        self.setCursorPosition(line, 0)
        on_screen = self.SendScintilla(QsciScintilla.SCI_LINESONSCREEN)
        visible = self.SendScintilla(QsciScintilla.SCI_VISIBLEFROMDOCLINE, line)
        self.setFirstVisibleLine(max(0, visible - on_screen // 2))
        self.setFocus()

    def select_chars(self, start: int, end: int) -> None:
        """Select by character offsets into text()."""
        text = self.text()
        first = len(text[:start].encode("utf-8"))
        last = first + len(text[start:end].encode("utf-8"))
        self.SendScintilla(QsciScintilla.SCI_SETSEL, first, last)

    def selected_line_range(self) -> tuple[int, int]:
        if not self.hasSelectedText():
            line = self.getCursorPosition()[0]
            return line, line
        first, _, last, index = self.getSelection()
        if index == 0 and last > first:
            last -= 1
        return first, last

    def _line_body(self, line: int) -> str:
        return self.text(line).rstrip("\r\n")

    def _replace_line_range(self, first: int, last: int, bodies: list[str]) -> None:
        """Swap lines first..last for new content, keeping each line's own ending."""
        endings = [self.text(n)[len(self._line_body(n)):] for n in range(first, last + 1)]
        new = "".join(body + end for body, end in zip(bodies, endings))
        self.setSelection(first, 0, last, len(self.text(last)))
        self.replaceSelectedText(new)
        self.setSelection(first, 0, last, len(self._line_body(last)))

    def toggle_comment(self) -> bool:
        comment = languages.LANGUAGES[self.language].comment
        if comment is None:
            return False
        prefix, suffix = comment
        first, last = self.selected_line_range()
        bodies = [self._line_body(n) for n in range(first, last + 1)]
        used = [b for b in bodies if b.strip()]
        if not used:
            return True
        commented = all(b.lstrip().startswith(prefix) and b.rstrip().endswith(suffix)
                        for b in used)
        indent = min(len(b) - len(b.lstrip()) for b in used)
        result = []
        for body in bodies:
            if not body.strip():
                result.append(body)
            elif commented:
                start = body.index(prefix)
                rest = body[start + len(prefix):].removeprefix(" ")
                if suffix:
                    rest = rest.rstrip().removesuffix(suffix).removesuffix(" ")
                result.append(body[:start] + rest)
            else:
                tail = f" {suffix}" if suffix else ""
                result.append(f"{body[:indent]}{prefix} {body[indent:]}{tail}")
        self._replace_line_range(first, last, result)
        return True

    def trim_trailing_space(self) -> None:
        text = self.text()
        self.splice(text, [(m.start(), m.end(), "")
                           for m in re.finditer(r"(?<![ \t])[ \t]+(?=[\r\n]|\Z)", text)])

    def sort_lines(self) -> None:
        if self.hasSelectedText():
            first, last = self.selected_line_range()
        else:
            last = self.lines() - 1
            if last > 0 and not self.text(last):
                last -= 1
            first = 0
        bodies = sorted(self._line_body(n) for n in range(first, last + 1))
        self._replace_line_range(first, last, bodies)

    def change_case(self, upper: bool) -> None:
        self.SendScintilla(QsciScintilla.SCI_UPPERCASE if upper else QsciScintilla.SCI_LOWERCASE)

    def command(self, message: int) -> None:
        self.SendScintilla(message)

    def release_shortcuts(self, sequences: list[QKeySequence]) -> None:
        """Unbind Scintilla keys that would swallow the window's menu shortcuts."""
        commands = self.standardCommands()
        for sequence in sequences:
            if sequence.isEmpty():
                continue
            key = sequence[0].toCombined()
            bound = commands.boundTo(key)
            if bound is not None:
                if bound.key() == key:
                    bound.setKey(0)
                else:
                    bound.setAlternateKey(0)

    # events ---------------------------------------------------------------
    def keyPressEvent(self, event) -> None:
        super().keyPressEvent(event)
        if event.key() == Qt.Key.Key_Insert:
            self.cursorMoved.emit()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.filesDropped.emit(
                [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
        else:
            super().dropEvent(event)
