"""Start the editor, or hand the files to the copy that is already running."""

from __future__ import annotations

import json
import os
import sys
import time
import traceback

from PyQt6.QtCore import QEvent, QLockFile
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME
from .icons import icon
from .main_window import MainWindow
from .session import Store
from .textio import digest


class _Application(QApplication):
    """Also receives the files macOS asks the app to open."""

    def __init__(self, arguments: list[str]) -> None:
        super().__init__(arguments)
        self.window: MainWindow | None = None
        self.pending: list[str] = []

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.FileOpen and event.file():
            if self.window:
                self.window.open_path(event.file())
            else:
                self.pending.append(event.file())
            return True
        return super().event(event)


def _forward(server_name: str, files: list[str]) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(server_name)
    if not socket.waitForConnected(3000):
        return False
    socket.write(json.dumps(files).encode("utf-8"))
    socket.waitForBytesWritten(3000)
    socket.disconnectFromServer()
    return True


def _serve(server: QLocalServer, window: MainWindow) -> None:
    def accept() -> None:
        connection = server.nextPendingConnection()

        def receive() -> None:
            try:
                files = json.loads(bytes(connection.readAll()).decode("utf-8"))
            except ValueError:
                files = []
            connection.deleteLater()
            window.showNormal() if window.isMinimized() else window.show()
            window.raise_()
            window.activateWindow()
            window.open_paths([f for f in files if isinstance(f, str)])

        if connection.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            receive()
        else:
            connection.disconnected.connect(receive)

    server.newConnection.connect(accept)


def _report_errors(store: Store) -> None:
    """Log unexpected errors and keep running, so open documents are not lost."""
    def hook(kind, value, trace) -> None:
        detail = "".join(traceback.format_exception(kind, value, trace))
        log = os.path.join(store.root, "error.log")
        try:
            with open(log, "a", encoding="utf-8") as handle:
                handle.write(f"--- {time.ctime()} ---\n{detail}\n")
        except OSError:
            pass
        print(detail, file=sys.stderr)
        QMessageBox.critical(None, APP_NAME, f"Something went wrong: {value}\n\nDetails: {log}")

    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    # Never pick up git or node from whichever folder the editor was started in.
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    if arguments[:1] == ["--self-test"]:
        from .selftest import run
        return run(arguments[1] if len(arguments) > 1 else None)
    app = _Application([APP_NAME])
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(icon("app"))

    store = Store()
    _report_errors(store)
    files = [os.path.abspath(a) for a in arguments]

    # A second copy would overwrite the first one's session, so only one may run.
    server_name = "notepadplus2-" + digest(store.root.lower().encode("utf-8"))[:16]
    lock = QLockFile(os.path.join(store.root, "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        if _forward(server_name, files):
            return 0
        QMessageBox.warning(None, APP_NAME, f"{APP_NAME} is already running but not responding.")
        return 1
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    QLocalServer.removeServer(server_name)
    server.listen(server_name)

    window = MainWindow(store)
    app.commitDataRequest.connect(lambda _: window.snapshot())  # Windows shutdown
    def activated(_state) -> None:
        window.check_external()
        window.tools.git.refresh()   # a commit may have happened elsewhere

    app.applicationStateChanged.connect(activated)
    app.aboutToQuit.connect(window.tools.shutdown)
    _serve(server, window)
    window.show()
    app.window = window
    window.open_paths(files + app.pending)
    code = app.exec()
    server.close()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
