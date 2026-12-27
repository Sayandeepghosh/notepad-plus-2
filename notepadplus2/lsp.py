"""A small Language Server Protocol client over a child process."""

from __future__ import annotations

import json
import os
from collections.abc import Callable

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, pyqtSignal

from . import resources

_CAPABILITIES = {
    "general": {"positionEncodings": ["utf-16"]},
    "textDocument": {
        "synchronization": {},
        "diagnostic": {},
        "completion": {"completionItem": {"snippetSupport": False}},
        "hover": {"contentFormat": ["plaintext"]},
        "definition": {},
    },
    "workspace": {"configuration": True},
}

_NO_DOWNLOADS = {"disableAutomaticTypeAcquisition": True,
                 "tsserver": {"automaticTypeAcquisition": {"enabled": False}}}
_SETTINGS = {
    "typescript": _NO_DOWNLOADS, "javascript": _NO_DOWNLOADS, "js/ts": _NO_DOWNLOADS,
    "json": {"validate": {"enable": True}},
    "css": {"validate": True}, "scss": {"validate": True}, "less": {"validate": True},
    "html": {},
}


def server_command(kind: str) -> list[str] | None:
    """The command for "typescript", "json", "html" or "css", if it is installed."""
    if kind == "typescript":
        native = resources.tsc_path()
        return [native, "--lsp", "--stdio"] if os.path.isfile(native) else None
    node = resources.node_path()
    script = os.path.join(resources.lsp_modules(), "vscode-langservers-extracted", "bin",
                          f"vscode-{kind}-language-server")
    return [node, script, "--stdio"] if node and os.path.isfile(script) else None


class LspClient(QObject):
    stopped = pyqtSignal(object)   # self

    def __init__(self, kind: str, command: list[str], parent=None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.ready = False
        self.dead = False
        self.can_pull = True
        self._buffer = bytearray()
        self._next_id = 0
        self._pending: dict[int, Callable] = {}
        self._queued: list[bytes] = []

        self.process = QProcess(self)
        self.process.setProgram(command[0])
        self.process.setArguments(command[1:])
        # Run from the server's own folder, never from the folder being edited.
        self.process.setWorkingDirectory(os.path.dirname(command[0]))
        if kind == "typescript":
            environment = QProcessEnvironment.systemEnvironment()
            environment.insert("PATH", "")   # it cannot run npm to fetch packages
            self.process.setProcessEnvironment(environment)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.process.start()
        self._send({"id": self._new_id(self._initialized), "method": "initialize", "params": {
            "processId": os.getpid(), "rootUri": None, "capabilities": _CAPABILITIES,
            "initializationOptions": {"provideFormatter": False,
                                      "handledSchemaProtocols": ["file"],
                                      "embeddedLanguages": {"css": True, "javascript": True}},
        }}, now=True)

    # sending ---------------------------------------------------------------
    def _new_id(self, callback: Callable) -> int:
        self._next_id += 1
        self._pending[self._next_id] = callback
        return self._next_id

    def _send(self, message: dict, now: bool = False) -> None:
        if self.dead:
            return
        body = json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8")
        frame = b"Content-Length: %d\r\n\r\n%s" % (len(body), body)
        if self.ready or now:
            self.process.write(frame)
        else:
            self._queued.append(frame)

    def notify(self, method: str, params: dict) -> None:
        self._send({"method": method, "params": params})

    def request(self, method: str, params: dict, callback: Callable) -> None:
        """callback(result) receives None if the server reports an error."""
        self._send({"id": self._new_id(callback), "method": method, "params": params})

    def _initialized(self, result) -> None:
        capabilities = (result or {}).get("capabilities", {})
        self.can_pull = bool(capabilities.get("diagnosticProvider"))
        self._send({"method": "initialized", "params": {}}, now=True)
        self._send({"method": "workspace/didChangeConfiguration",
                    "params": {"settings": _SETTINGS}}, now=True)
        self.ready = True
        for frame in self._queued:
            self.process.write(frame)
        self._queued.clear()

    # receiving -------------------------------------------------------------
    def _read(self) -> None:
        self._buffer += bytes(self.process.readAllStandardOutput())
        while True:
            end = self._buffer.find(b"\r\n\r\n")
            if end < 0:
                return
            length = 0
            for header in bytes(self._buffer[:end]).split(b"\r\n"):
                name, _, value = header.partition(b":")
                if name.lower() == b"content-length":
                    length = int(value)
            if len(self._buffer) < end + 4 + length:
                return
            body = bytes(self._buffer[end + 4:end + 4 + length])
            del self._buffer[:end + 4 + length]
            try:
                self._handle(json.loads(body))
            except ValueError:
                continue

    def _handle(self, message: dict) -> None:
        if "method" in message:
            if "id" in message:
                self._answer(message)
            return
        callback = self._pending.pop(message.get("id"), None)
        if callback is not None:
            callback(message.get("result"))

    def _answer(self, message: dict) -> None:
        method = message["method"]
        reply: dict = {"id": message["id"], "result": None}
        if method == "workspace/configuration":
            reply["result"] = [_SETTINGS.get(item.get("section"))
                               for item in message["params"]["items"]]
        elif method == "workspace/applyEdit":
            reply["result"] = {"applied": False}
        elif method == "vscode/content":   # a schema from the internet: not fetched
            del reply["result"]
            reply["error"] = {"code": -32001, "message": "Remote schemas are turned off."}
        self._send(reply, now=True)

    # lifetime --------------------------------------------------------------
    def _error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._finished()

    def _finished(self, *_) -> None:
        if not self.dead:
            self.dead = True
            self._pending.clear()
            self.stopped.emit(self)

    def shutdown(self) -> None:
        if self.dead:
            return
        self._send({"id": self._new_id(lambda _: None), "method": "shutdown"}, now=True)
        self._send({"method": "exit"}, now=True)
        self.dead = True
        self.process.closeWriteChannel()
        if not self.process.waitForFinished(1500):
            self.process.kill()
            self.process.waitForFinished(1000)
