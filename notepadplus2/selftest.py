"""Start-up check run inside a packaged build: notepad+2 --self-test report.txt

It uses a throwaway data folder, so it never touches the user's session.
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
import time
import traceback


def run(report: str | None) -> int:
    work = tempfile.mkdtemp(prefix="notepadplus2-selftest-")
    os.environ["NOTEPADPLUS2_DATA"] = os.path.join(work, "data")
    lines: list[str] = []
    failed = 0

    def check(name: str, ok: bool, detail: object = "") -> None:
        nonlocal failed
        failed += not ok
        lines.append(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": {detail}"))

    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication

        app = QApplication(["self-test"])
        from . import resources
        from .main_window import MainWindow
        from .session import Store

        def wait(condition, seconds: float = 30) -> bool:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
                if condition():
                    return True
                time.sleep(0.02)
            return False

        errors: list[str] = []
        sys.excepthook = lambda *e: errors.append("".join(traceback.format_exception(*e)))
        window = MainWindow(Store())
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        lines.append(f"{platform.platform()} {platform.machine()}")
        check("window opens", bool(window.editors()))

        samples = {
            "a.ts": "const s: string = 5;\n",
            "a.json": '{"a": 1,, "b": 2}\n',
            "a.css": "a { color: red }\nb { \n",
            "a.md": "# Title\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
            "a.ps1": "function Get-Thing { $x = 'y' }\n",
        }
        for name, text in samples.items():
            path = os.path.join(work, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            window.open_path(path)
            editor = window.current_editor()
            check(f"open {name}", editor.path == path and editor.lexer() is not None
                  or name == "a.csv", editor.path)
            if name in ("a.ts", "a.json", "a.css"):
                check(f"language server reports errors in {name}",
                      wait(lambda: window.tools.intel.problems(editor)),
                      "no diagnostics")
            if name == "a.md":
                window.tools.show_preview()
                check("markdown preview", wait(
                    lambda: "Title" in window.tools.preview.browser.toPlainText(), 10))
        check("node found", bool(resources.node_path()), "not bundled and not on PATH")
        check("html server installed",
              os.path.isdir(os.path.join(resources.lsp_modules(), "vscode-langservers-extracted")))
        check("no unexpected errors", not errors, errors[:2])
        window.close()
        app.processEvents()
    except Exception:   # report anything, a packaged app has no console
        failed += 1
        lines.append("FAIL crashed:\n" + traceback.format_exc())
    shutil.rmtree(work, ignore_errors=True)
    lines.append(f"failed: {failed}")
    text = "\n".join(lines) + "\n"
    if report:
        with open(report, "w", encoding="utf-8") as handle:
            handle.write(text)
    if sys.stdout:
        print(text)
    return 1 if failed else 0
