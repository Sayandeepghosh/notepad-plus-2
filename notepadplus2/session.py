"""Settings, the open-tab session, and backups of unsaved text."""

from __future__ import annotations

import json
import os
import sys
import time

from .textio import write_atomic


def _config_root() -> str:
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        return os.environ.get("APPDATA") or home
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support")
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")


def data_dir() -> str:
    path = os.environ.get("NOTEPADPLUS2_DATA") or os.path.join(_config_root(), "notepad+2")
    # Backups hold document text, so keep the folder private to this user.
    os.makedirs(os.path.join(path, "backup"), mode=0o700, exist_ok=True)
    return path


class Store:
    def __init__(self) -> None:
        self.root = data_dir()
        self.settings_path = os.path.join(self.root, "settings.json")
        self.session_path = os.path.join(self.root, "session.json")
        # Backups this run wrote or restored. Only these may ever be deleted.
        self._owned: set[str] = set()
        self.warning: str | None = None

    # settings -------------------------------------------------------------
    def load_settings(self) -> dict:
        return self._load_json(self.settings_path) or {}

    def save_settings(self, settings: dict) -> None:
        self._save_json(self.settings_path, settings)

    # session --------------------------------------------------------------
    def load_session(self) -> dict | None:
        return self._load_json(self.session_path)

    def save_session(self, session: dict) -> None:
        self._save_json(self.session_path, session)
        referenced = {
            doc["id"]
            for view in session.get("views", [])
            for doc in view.get("docs", [])
            if doc.get("dirty")
        }
        for doc_id in self._owned - referenced:
            try:
                os.remove(self.backup_path(doc_id))
            except FileNotFoundError:
                pass
            except OSError:
                continue
            self._owned.discard(doc_id)

    # backups --------------------------------------------------------------
    def backup_path(self, doc_id: str) -> str:
        return os.path.join(self.root, "backup", f"{doc_id}.txt")

    def write_backup(self, doc_id: str, text: str) -> None:
        write_atomic(self.backup_path(doc_id), text.encode("utf-8"))
        self._owned.add(doc_id)

    def read_backup(self, doc_id: str) -> str:
        with open(self.backup_path(doc_id), "rb") as handle:
            return handle.read().decode("utf-8")

    def adopt(self, doc_id: str) -> None:
        """Call once a backup is safely back in a tab; only then may it be deleted."""
        self._owned.add(doc_id)

    # helpers --------------------------------------------------------------
    def _load_json(self, path: str) -> dict | None:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                value = json.load(handle)
            if not isinstance(value, dict):
                raise ValueError("not an object")
            return value
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            # Keep the damaged file for recovery instead of overwriting it.
            saved = f"{path}.damaged-{int(time.time())}"
            try:
                os.replace(path, saved)
            except OSError:
                saved = path
            self.warning = (
                f"Could not read {os.path.basename(path)} ({error}).\n\n"
                f"It was kept at:\n{saved}\n\n"
                f"Unsaved text from earlier sessions is in:\n{os.path.join(self.root, 'backup')}"
            )
            return None

    @staticmethod
    def _save_json(path: str, value: dict) -> None:
        write_atomic(path, json.dumps(value, indent=1).encode("utf-8"))
