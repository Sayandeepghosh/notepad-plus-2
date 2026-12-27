"""Locations of bundled files, both in a source checkout and in a packaged build."""

from __future__ import annotations

import os
import platform
import shutil
import sys

EXE = ".exe" if sys.platform == "win32" else ""


def base_dir() -> str:
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin":  # notepad+2.app/Contents/MacOS -> Contents/Resources
            folder = os.path.dirname(os.path.abspath(sys.executable))
            return os.path.join(os.path.dirname(folder), "Resources")
        return sys._MEIPASS  # the "_internal" folder of a packaged build
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def node_path() -> str | None:
    bundled = os.path.join(base_dir(), "node", "node" + EXE)
    return bundled if os.path.isfile(bundled) else shutil.which("node")


def lsp_modules() -> str:
    return os.path.join(base_dir(), "lsp", "node_modules")


def tsc_path() -> str:
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    system = {"win32": "win32", "darwin": "darwin"}.get(sys.platform, "linux")
    return os.path.join(lsp_modules(), "@typescript", f"typescript-{system}-{arch}",
                        "lib", "tsc" + EXE)
