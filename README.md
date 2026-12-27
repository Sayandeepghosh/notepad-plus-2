<p align="center">
  <img src="docs/logo.svg" width="96" alt="notepad+2 logo">
</p>

<h1 align="center">notepad+2</h1>

<p align="center">
  The familiar Notepad++ layout, with the things it leaves to plugins built in.<br>
  Written from scratch for Windows, Linux and macOS.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-3c3c3c" alt="Windows, Linux, macOS">
  <img src="https://img.shields.io/badge/license-GPL%20v3-2e7d32" alt="GPL v3">
  <img src="https://img.shields.io/badge/built%20with-PyQt6%20%2B%20QScintilla-faaa3c" alt="PyQt6 and QScintilla">
</p>

<p align="center">
  <a href="../../releases/latest"><b>Download</b></a> &nbsp;·&nbsp;
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#keyboard-shortcuts">Shortcuts</a> &nbsp;·&nbsp;
  <a href="#build-it-yourself">Build</a>
</p>

![The editor with a TypeScript file, document map and function list](docs/screenshots/editor.png)

Menu bar, toolbar, tabs, document map, function list and status bar sit where a Notepad++ user
expects them. Unsaved tabs come back after a restart.

## Features

### Replace across files, and see it first

Every match is shown before and after. Untick the ones you want to keep, apply the rest, and undo
the whole run if it was wrong.

![Find in Files with a before and after preview](docs/screenshots/find-in-files.png)

### Compare, history and Git

Compare two tabs or files side by side. Every save is kept in a local history you can compare and
restore from. In a Git repository, changed lines are marked in the margin.

![Side-by-side comparison with the last commit](docs/screenshots/compare.png)

### Code intelligence

Errors are underlined as you type, with completion for JavaScript, TypeScript, JSON, HTML and CSS,
and go to definition for all of these except JSON. The language servers ship inside the app.

![Dark theme with two files side by side and errors marked](docs/screenshots/dark-split.png)

### Logs that keep growing

The log viewer follows a file and filters it by level, text or regular expression. Stack traces
stay with the error they belong to.

![Log viewer in the dark theme](docs/screenshots/log-viewer.png)

### Previews

Markdown renders as you type, and CSV opens as a table you can sort.

![Markdown preview](docs/screenshots/preview.png)

### Also built in

- Command search: type part of a menu command's name
- Format, minify and validate JSON and XML
- Split view, or the same document in both panes
- Multi-cursor and column editing, macros, bookmarks, marking
- Encoding and line-ending conversion without silent data loss
- Printing, light and dark themes

## Download

Get the archive for your system from the [latest release](../../releases/latest).

| System | File ends with | Start it |
|---|---|---|
| Windows 10 and 11, x64 | `windows-x64.zip` | Unzip, run `notepad+2.exe` |
| Linux x64, glibc 2.39+ (Ubuntu 24.04 or newer) | `linux-x64.tar.gz` | Extract, run `./notepad+2/notepad+2` |
| macOS 15 or newer, Apple silicon | `macos-arm64.zip` | Unzip, move the app to Applications |
| macOS 15 or newer, Intel | `macos-x64.zip` | Unzip, move the app to Applications |

The builds are not code-signed. On Windows, choose **More info > Run anyway** if SmartScreen
appears. On macOS, try to open the app once, then allow it under
**System Settings > Privacy & Security**.

## Keyboard shortcuts

On macOS, use Cmd in place of Ctrl.

| Action | Keys | Action | Keys |
|---|---|---|---|
| Command search | `Ctrl+Shift+A` | Compare with | `Ctrl+Alt+C` |
| Find in Files | `Ctrl+Shift+F` | Local history | `Ctrl+Alt+H` |
| Replace | `Ctrl+H` | Git changes | `Ctrl+Alt+G` |
| Mark | `Ctrl+M` | Preview | `Ctrl+Alt+P` |
| Go to line | `Ctrl+G` | Log viewer | `Ctrl+Alt+L` |
| Complete | `Ctrl+Space` | Format JSON or XML | `Ctrl+Alt+Shift+F` |
| Go to definition | `F12` | Next problem | `F8` |
| Select next occurrence | `Ctrl+Alt+D` | Clone to other view | `Ctrl+Alt+K` |

## Run from source

Needs Python 3.12+, Node.js 22.22+ and Git.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # Linux and macOS: .venv/bin/python
npm --prefix lsp ci --ignore-scripts
.venv/Scripts/python run.py
```

## Build it yourself

```bash
.venv/Scripts/python -m pip install -r requirements-build.txt
.venv/Scripts/python build.py
```

This packages the app for the system it runs on and then self-tests the result. The
[build workflow](.github/workflows/build.yml) does the same for all four targets.

## Where your data lives

Settings, open tabs, backups of unsaved text and local history stay on your computer:

| System | Folder |
|---|---|
| Windows | `%APPDATA%\notepad+2` |
| Linux | `~/.config/notepad+2` |
| macOS | `~/Library/Application Support/notepad+2` |

Local history keeps 50 versions of each file up to 5 MB.

## Limits

- Files over 10 MB open without highlighting, map or autocomplete. Files over 512 MB are refused.
- Function list, code intelligence and Git markers are off for files over 1 MB.
- Binary and UTF-32 files are not opened.
- Find in Files skips links and files over 20 MB, and stops at 10,000 matches.
- Regular expressions use Python syntax: `(?P<name>...)` for named groups, no `\R` or `\K`.
- Macros repeated thousands of times are slow.
- Notepad++ plugins and custom language files do not work.

## License

[GPL v3](LICENSE), because PyQt6 and QScintilla are GPL. If you share a build, share the source
too. Bundled components are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

notepad+2 is an independent project and is not affiliated with Notepad++.
