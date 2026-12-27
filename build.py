"""Package notepad+2 for the operating system this runs on.

    python build.py [--out dist]

Needs: the packages in requirements-build.txt, Node.js 22.22 or newer, and npm.
PyInstaller cannot cross-compile, so run this once on each target system.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "notepad+2"
SYSTEM = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"

sys.path.insert(0, str(ROOT))
from notepadplus2 import __version__  # noqa: E402


def run(*command, **kwargs) -> None:
    print("+", " ".join(str(c) for c in command), flush=True)
    subprocess.run([str(c) for c in command], check=True, **kwargs)


def make_icon(work: Path) -> Path:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PIL import Image
    from PyQt6.QtWidgets import QApplication

    from notepadplus2.icons import icon

    app = QApplication.instance() or QApplication(["icon"])
    png = work / "icon.png"
    icon("app").pixmap(256, 256).save(str(png))
    if SYSTEM == "linux":
        return png
    target = work / ("icon.ico" if SYSTEM == "windows" else "icon.icns")
    image = Image.open(png)
    if SYSTEM == "macos":
        image = image.resize((1024, 1024), Image.LANCZOS)
    image.save(target)
    del app
    return target


def node_license(node: Path) -> bytes:
    for candidate in (node.parent / "LICENSE", node.parent.parent / "LICENSE"):
        if candidate.is_file():
            return candidate.read_bytes()
    version = subprocess.run([node, "--version"], capture_output=True, text=True,
                             check=True).stdout.strip()
    url = f"https://raw.githubusercontent.com/nodejs/node/{version}/LICENSE"
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def copy_language_servers(resources: Path, node: Path) -> None:
    def skip(folder: str, names: list[str]) -> set[str]:
        unused = {".bin", "test", "eslint-language-server", "markdown-language-server",
                  "vscode-markdown-languageservice"}
        return {n for n in names if n in unused or n.endswith((".map", ".md.bak"))}

    shutil.copytree(ROOT / "lsp" / "node_modules", resources / "lsp" / "node_modules",
                    ignore=skip)
    (resources / "node").mkdir()
    target = resources / "node" / ("node.exe" if SYSTEM == "windows" else "node")
    shutil.copy2(node, target)
    target.chmod(0o755)
    (resources / "node" / "LICENSE").write_bytes(node_license(node))


def trim(app_dir: Path) -> None:
    """Drop Qt parts a widgets-only, English-only editor never loads."""
    for path in list(app_dir.rglob("*")):
        name = path.name.lower()
        if path.is_file() and (name == "opengl32sw.dll"
                               or ("translations" in path.parts and name.endswith(".qm"))
                               or name in ("qpdf.dll", "libqpdf.so", "libqpdf.dylib",
                                           "qt6pdf.dll", "libqt6pdf.so.6")):
            path.unlink()
    for path in list(app_dir.rglob("*")):   # macOS links into removed files
        if path.is_symlink() and not path.exists():
            path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "dist"))
    out = Path(parser.parse_args().out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if SYSTEM == "windows" else "npm")
    if not node or not npm:
        raise SystemExit("Node.js and npm must be on PATH.")
    run(npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=ROOT / "lsp")

    with tempfile.TemporaryDirectory(prefix="notepadplus2-build-") as temporary:
        work = Path(temporary)
        stage = work / "dist"
        options = [
            "--noconfirm", "--clean", "--windowed", "--onedir", "--name", NAME,
            "--icon", make_icon(work), "--distpath", stage, "--workpath", work / "work",
            "--specpath", work, "--paths", ROOT,
            "--exclude-module", "tkinter", "--exclude-module", "PIL",
        ]
        if SYSTEM == "macos":
            options += ["--osx-bundle-identifier", "io.github.sayandeepghosh.notepadplus2"]
        run(sys.executable, "-m", "PyInstaller", *options, ROOT / "run.py")

        if SYSTEM == "macos":
            bundle = stage / f"{NAME}.app"
            resources = bundle / "Contents" / "Resources"
            executable = bundle / "Contents" / "MacOS" / NAME
        else:
            bundle = stage / NAME
            resources = bundle / "_internal"
            executable = bundle / (NAME + (".exe" if SYSTEM == "windows" else ""))

        trim(bundle)
        copy_language_servers(resources, Path(node))
        license_folder = resources if SYSTEM == "macos" else bundle
        shutil.copy2(ROOT / "LICENSE", license_folder / "LICENSE")
        shutil.copy2(ROOT / "THIRD_PARTY.md", license_folder / "THIRD_PARTY.md")
        if SYSTEM == "macos":
            # Adding files broke PyInstaller's signature; Apple silicon refuses to run that.
            run("codesign", "--force", "--deep", "--sign", "-", bundle)

        report = work / "selftest.txt"
        environment = dict(os.environ)
        if SYSTEM == "linux" and not environment.get("DISPLAY"):
            environment["QT_QPA_PLATFORM"] = "offscreen"
        elif SYSTEM != "linux":
            environment.pop("QT_QPA_PLATFORM", None)
        environment["PATH"] = os.defpath if SYSTEM != "windows" else os.environ["SystemRoot"]
        result = subprocess.run([executable, "--self-test", report], env=environment,
                                timeout=300)
        print(report.read_text(encoding="utf-8") if report.exists() else "no report")
        if result.returncode != 0:
            raise SystemExit("The packaged app failed its self-test.")

        base = f"{NAME}-{__version__}-{SYSTEM}-{ARCH}"
        if SYSTEM == "windows":
            archive = shutil.make_archive(str(out / base), "zip", stage, NAME)
        elif SYSTEM == "linux":
            archive = shutil.make_archive(str(out / base), "gztar", stage, NAME)
        else:
            archive = str(out / f"{base}.zip")
            run("ditto", "-c", "-k", "--keepParent", bundle, archive)
        print(f"Built {archive} ({os.path.getsize(archive) / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
