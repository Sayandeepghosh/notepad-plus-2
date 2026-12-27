"""Connects open documents to language servers: errors, completion, definition."""

from __future__ import annotations

import os
import re

from PyQt6.Qsci import QsciScintilla
from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal

from .editor import (ERROR_INDICATOR, PROBLEM_ERROR, PROBLEM_WARNING, WARNING_INDICATOR,
                     Editor)
from .lsp import LspClient, server_command

SIZE_LIMIT = 1024 * 1024
_SERVERS = {"JavaScript": "typescript", "TypeScript": "typescript", "JSON": "json",
            "HTML": "html", "CSS": "css"}
_EXTENSIONS = {"JavaScript": "js", "TypeScript": "ts", "JSON": "json", "HTML": "html",
               "CSS": "css"}
_TRIGGERS = {"typescript": ".\"'/@<", "json": "\"", "html": "<=/\"", "css": ":-@"}
_PREFIX = re.compile(r"[\w$-]*$")
_SNIPPET = re.compile(r"\$\{\d+:([^}]*)\}|\$\{\d+\}|\$\d+")


def _language_id(language: str, path: str | None) -> str:
    extension = os.path.splitext(path or "")[1].lower().lstrip(".")
    special = {"jsx": "javascriptreact", "tsx": "typescriptreact", "jsonc": "jsonc",
               "scss": "scss", "less": "less"}
    return special.get(extension, language.lower())


class _Doc:
    def __init__(self, client: LspClient, uri: str, language: str) -> None:
        self.client = client
        self.uri = uri
        self.language = language
        self.version = 0
        self.revision = -1
        self.editor: Editor | None = None
        self.problems: list[tuple[int, int, int, str]] = []   # start, end, severity, message


class CodeIntelligence(QObject):
    problemsChanged = pyqtSignal(object)      # Editor
    message = pyqtSignal(str)
    openLocation = pyqtSignal(str, int, int)  # path, line, UTF-16 column

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.enabled = True
        self.clients: dict[str, LspClient] = {}
        self.failures: dict[str, int] = {}
        self.docs: dict[str, _Doc] = {}       # by document id
        self.items: list[dict] = []
        self.sync_timer = QTimer(self, singleShot=True, interval=350)
        self.sync_timer.timeout.connect(self._sync_all)
        self.completion_timer = QTimer(self, singleShot=True, interval=90)
        self.completion_timer.timeout.connect(self._complete_now)
        self.completion_editor: Editor | None = None

    # documents -------------------------------------------------------------
    def attach_view(self, editor: Editor) -> None:
        """Hook one editor widget's signals. Call once per view."""
        editor.textChanged.connect(lambda e=editor: self._changed(e))
        editor.SCN_CHARADDED.connect(lambda code, e=editor: self._typed(e, code))
        editor.SCN_AUTOCSELECTION.connect(lambda *args, e=editor: self._chosen(e, args))
        editor.SCN_DWELLSTART.connect(lambda pos, *_, e=editor: self._hover(e, pos))
        editor.SCN_DWELLEND.connect(
            lambda *_, e=editor: e.SendScintilla(QsciScintilla.SCI_CALLTIPCANCEL))

    def _client(self, kind: str) -> LspClient | None:
        client = self.clients.get(kind)
        if client is not None and not client.dead:
            return client
        if self.failures.get(kind, 0) >= 3:
            return None
        command = server_command(kind)
        if command is None:
            if kind not in self.failures:
                self.message.emit(f"Code intelligence for {kind} is not installed.")
            self.failures[kind] = 3
            return None
        client = LspClient(kind, command, self)
        client.stopped.connect(self._stopped)
        self.clients[kind] = client
        return client

    def _stopped(self, client: LspClient) -> None:
        self.failures[client.kind] = self.failures.get(client.kind, 0) + 1
        for doc_id, doc in list(self.docs.items()):
            if doc.client is client:
                del self.docs[doc_id]
                if doc.editor is not None:
                    self._show(doc.editor, [])
                    doc.editor.set_word_completion(True)
        self.message.emit(f"The {client.kind} language server stopped.")

    def update(self, editor: Editor) -> None:
        """Open, reopen or close the server's copy to match the editor."""
        kind = _SERVERS.get(editor.language)
        if not self.enabled or editor.length_bytes() > SIZE_LIMIT:
            kind = None
        if editor.path:
            uri = QUrl.fromLocalFile(editor.path).toString(QUrl.ComponentFormattingOption.FullyEncoded)
        else:
            uri = f"untitled:new-{editor.untitled_number}.{_EXTENSIONS.get(editor.language, 'txt')}"
        language = _language_id(editor.language, editor.path)

        doc = self.docs.get(editor.doc_id)
        if doc and (not kind or doc.client.kind != kind or doc.uri != uri
                    or doc.language != language):
            self.close(editor)
            doc = None
        if doc:
            doc.editor = editor
            editor.set_word_completion(False)
            return
        client = self._client(kind) if kind else None
        if client is None:
            editor.set_word_completion(True)
            return
        doc = self.docs[editor.doc_id] = _Doc(client, uri, language)
        doc.editor = editor
        doc.revision = editor.revision
        editor.set_word_completion(False)
        client.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": language, "version": 0, "text": editor.text()}})
        self._pull(doc)

    def close(self, editor: Editor) -> None:
        doc = self.docs.pop(editor.doc_id, None)
        if doc:
            doc.client.notify("textDocument/didClose", {"textDocument": {"uri": doc.uri}})
            self._show(editor, [])

    def set_enabled(self, on: bool, editors: list[Editor]) -> None:
        self.enabled = on
        self.failures.clear()
        for editor in editors:
            self.update(editor)

    def shutdown(self) -> None:
        self.sync_timer.stop()
        self.completion_timer.stop()
        self.docs.clear()
        for client in self.clients.values():
            client.shutdown()
        self.clients.clear()

    def _changed(self, editor: Editor) -> None:
        doc = self.docs.get(editor.doc_id)
        if doc:
            doc.editor = editor
            self.sync_timer.start()

    def _sync(self, doc: _Doc) -> None:
        editor = doc.editor
        if editor is None or doc.revision == editor.revision:
            return
        doc.revision = editor.revision
        doc.version += 1
        doc.client.notify("textDocument/didChange", {
            "textDocument": {"uri": doc.uri, "version": doc.version},
            "contentChanges": [{"text": editor.text()}]})

    def _sync_all(self) -> None:
        for doc in list(self.docs.values()):
            if doc.editor is not None and doc.revision != doc.editor.revision:
                self._sync(doc)
                self._pull(doc)

    # positions --------------------------------------------------------------
    @staticmethod
    def _position(editor: Editor, byte: int) -> dict:
        send = editor.SendScintilla
        line = send(QsciScintilla.SCI_LINEFROMPOSITION, byte)
        start = send(QsciScintilla.SCI_POSITIONFROMLINE, line)
        before = editor.text(line).encode("utf-8")[:byte - start].decode("utf-8", "ignore")
        return {"line": line, "character": len(before.encode("utf-16-le")) // 2}

    @staticmethod
    def byte_position(editor: Editor, position: dict) -> int:
        line = min(position["line"], editor.lines() - 1)
        start = editor.SendScintilla(QsciScintilla.SCI_POSITIONFROMLINE, line)
        units = editor.text(line).rstrip("\r\n").encode("utf-16-le")
        before = units[:position["character"] * 2].decode("utf-16-le", "ignore")
        return start + len(before.encode("utf-8"))

    def _params(self, doc: _Doc, byte: int) -> dict:
        return {"textDocument": {"uri": doc.uri}, "position": self._position(doc.editor, byte)}

    # problems --------------------------------------------------------------
    def _pull(self, doc: _Doc) -> None:
        version = doc.version

        def received(result) -> None:
            editor = doc.editor
            if (result is None or editor is None or version != doc.version
                    or self.docs.get(editor.doc_id) is not doc):
                return
            if result.get("kind") != "unchanged":
                self._show(editor, result.get("items", []), doc)

        doc.client.request("textDocument/diagnostic",
                           {"textDocument": {"uri": doc.uri}}, received)

    def _show(self, editor: Editor, items: list[dict], doc: _Doc | None = None) -> None:
        editor.clear_indicator(ERROR_INDICATOR)
        editor.clear_indicator(WARNING_INDICATOR)
        editor.markerDeleteAll(PROBLEM_ERROR)
        editor.markerDeleteAll(PROBLEM_WARNING)
        problems = []
        for item in items:
            severity = item.get("severity", 1)
            if severity > 2:
                continue
            start = self.byte_position(editor, item["range"]["start"])
            end = self.byte_position(editor, item["range"]["end"])
            problems.append((start, end, severity, item.get("message", "")))
            editor.fill_indicator(ERROR_INDICATOR if severity == 1 else WARNING_INDICATOR,
                                  start, end)
            editor.markerAdd(item["range"]["start"]["line"],
                             PROBLEM_ERROR if severity == 1 else PROBLEM_WARNING)
        if doc:
            doc.problems = sorted(problems)
        self.problemsChanged.emit(editor)

    def problems(self, editor: Editor) -> list[tuple[int, int, int, str]]:
        doc = self.docs.get(editor.doc_id)
        return doc.problems if doc else []

    def next_problem(self, editor: Editor) -> None:
        problems = self.problems(editor)
        if not problems:
            self.message.emit("No problems found in this document.")
            return
        here = editor.SendScintilla(QsciScintilla.SCI_GETCURRENTPOS)
        start, _, _, text = next((p for p in problems if p[0] > here), problems[0])
        line = editor.SendScintilla(QsciScintilla.SCI_LINEFROMPOSITION, start)
        editor.ensureLineVisible(line)
        editor.SendScintilla(QsciScintilla.SCI_GOTOPOS, start)
        self.message.emit(text)

    # completion ------------------------------------------------------------
    def _typed(self, editor: Editor, code: int) -> None:
        doc = self.docs.get(editor.doc_id)
        if not doc or editor.SendScintilla(QsciScintilla.SCI_GETSELECTIONS) > 1:
            return
        character = chr(code) if 0 < code < 0x110000 else ""
        identifier = character.isalnum() or character in "_$"
        if identifier and editor.SendScintilla(QsciScintilla.SCI_AUTOCACTIVE):
            return   # Scintilla narrows the open list itself
        if identifier or character in _TRIGGERS[doc.client.kind]:
            self.completion_editor = editor
            self.completion_timer.start()

    def complete(self, editor: Editor) -> None:
        """Explicit request (Ctrl+Space)."""
        if editor.doc_id not in self.docs:
            editor.autoCompleteFromDocument()
            return
        self.completion_editor = editor
        self._complete_now()

    def _complete_now(self) -> None:
        editor = self.completion_editor
        doc = self.docs.get(editor.doc_id) if editor else None
        if not doc:
            return
        doc.editor = editor
        if doc.revision != editor.revision:
            self._sync(doc)
            self.sync_timer.start()
            doc.revision = editor.revision
            self._pull(doc)
        caret = editor.SendScintilla(QsciScintilla.SCI_GETCURRENTPOS)
        revision = editor.revision

        def received(result) -> None:
            if (editor.revision != revision
                    or editor.SendScintilla(QsciScintilla.SCI_GETCURRENTPOS) != caret):
                return
            items = result.get("items", []) if isinstance(result, dict) else result or []
            self._offer(editor, caret, items)

        doc.client.request("textDocument/completion", self._params(doc, caret), received)

    def _offer(self, editor: Editor, caret: int, items: list[dict]) -> None:
        position = self._position(editor, caret)
        line = editor.text(position["line"]).encode("utf-16-le")[:position["character"] * 2]
        prefix = _PREFIX.search(line.decode("utf-16-le", "ignore")).group()
        wanted = prefix.lower()
        matching = [i for i in items
                    if i.get("filterText", i["label"]).lstrip("\"<.").lower().startswith(wanted)
                    and "\n" not in i["label"]]
        matching.sort(key=lambda i: (i.get("sortText", i["label"]), i["label"].lower()))
        self.items = matching[:100]
        if not self.items or (len(self.items) == 1 and self.items[0]["label"] == prefix):
            return
        send = editor.SendScintilla
        send(QsciScintilla.SCI_AUTOCSETSEPARATOR, ord("\n"))
        send(QsciScintilla.SCI_AUTOCSETIGNORECASE, True)
        send(QsciScintilla.SCI_AUTOCSETORDER, 2)   # SC_ORDER_CUSTOM: keep the server's order
        send(QsciScintilla.SCI_AUTOCSETAUTOHIDE, True)
        labels = "\n".join(i["label"] for i in self.items).encode("utf-8")
        send(QsciScintilla.SCI_AUTOCSHOW, len(prefix.encode("utf-8")), labels)

    def _chosen(self, editor: Editor, args: tuple) -> None:
        """Replace Scintilla's plain insertion with the server's intended edit."""
        if editor.doc_id not in self.docs or not self.items:
            return
        label = args[0]
        if isinstance(label, bytes):
            label = label.decode("utf-8", "replace")
        item = next((i for i in self.items if i["label"] == label), None)
        if item is None:
            return
        send = editor.SendScintilla
        send(QsciScintilla.SCI_AUTOCCANCEL)
        caret = send(QsciScintilla.SCI_GETCURRENTPOS)
        edit = item.get("textEdit")
        if edit:
            text = edit["newText"]
            span = edit.get("range") or edit.get("replace")
            start = self.byte_position(editor, span["start"])
        else:
            text = item.get("insertText") or item["label"]
            position = self._position(editor, caret)
            line = editor.text(position["line"]).encode("utf-16-le")[:position["character"] * 2]
            prefix = _PREFIX.search(line.decode("utf-16-le", "ignore")).group()
            start = caret - len(prefix.encode("utf-8"))
        if item.get("insertTextFormat") == 2:
            text = _SNIPPET.sub(lambda m: m.group(1) or "", text)
        data = text.encode("utf-8")
        send(QsciScintilla.SCI_SETTARGETSTART, start)
        send(QsciScintilla.SCI_SETTARGETEND, caret)
        send(QsciScintilla.SCI_REPLACETARGET, len(data), data)
        send(QsciScintilla.SCI_GOTOPOS, start + len(data))

    # hover and definition --------------------------------------------------
    def _calltip(self, editor: Editor, byte: int, text: str) -> None:
        lines = text.strip().splitlines()[:12]
        text = "\n".join(line[:110] for line in lines)
        if text:
            editor.SendScintilla(QsciScintilla.SCI_CALLTIPSHOW, byte, text.encode("utf-8"))

    def _hover(self, editor: Editor, byte: int) -> None:
        doc = self.docs.get(editor.doc_id)
        if byte < 0 or not doc or not editor.isActiveWindow():
            return
        for start, end, _, text in doc.problems:
            if start <= byte <= max(end, start + 1):
                self._calltip(editor, byte, text)
                return

        def received(result) -> None:
            contents = (result or {}).get("contents")
            if isinstance(contents, list):
                contents = "\n".join(c if isinstance(c, str) else c.get("value", "")
                                     for c in contents)
            elif isinstance(contents, dict):
                contents = contents.get("value", "")
            if contents and editor.underMouse():
                self._calltip(editor, byte, re.sub(r"(?m)^```\w*$\n?", "", contents))

        doc.editor = editor
        self._sync(doc)
        doc.client.request("textDocument/hover", self._params(doc, byte), received)

    def definition(self, editor: Editor) -> None:
        doc = self.docs.get(editor.doc_id)
        if not doc:
            self.message.emit("Go to Definition needs a JavaScript, TypeScript, "
                              "HTML or CSS file.")
            return
        doc.editor = editor
        self._sync(doc)
        self._pull(doc)

        def received(result) -> None:
            if isinstance(result, dict):
                result = [result]
            if not result:
                self.message.emit("No definition found.")
                return
            target = result[0]
            uri = target.get("targetUri") or target["uri"]
            start = (target.get("targetSelectionRange") or target["range"])["start"]
            if uri == doc.uri:
                self.openLocation.emit(editor.path or "", start["line"], start["character"])
            elif uri.startswith("file:"):
                self.openLocation.emit(QUrl(uri).toLocalFile(), start["line"],
                                       start["character"])
            else:
                self.message.emit("The definition is built in and has no file to open.")

        doc.client.request("textDocument/definition", self._params(
            doc, editor.SendScintilla(QsciScintilla.SCI_GETCURRENTPOS)), received)
