"""Local history: a copy of each saved version of a file."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time

from .textio import digest, write_atomic

MAX_VERSIONS = 50
MAX_FILE_BYTES = 5 * 1024 * 1024


class History:
    def __init__(self, data_root: str) -> None:
        self.root = os.path.join(data_root, "history")

    def _folder(self, path: str) -> str:
        key = os.path.normcase(os.path.realpath(path)).encode("utf-8", "surrogatepass")
        return os.path.join(self.root, hashlib.sha1(key).hexdigest())

    def versions(self, path: str) -> list[dict]:
        """Oldest first: {"id", "time", "size", "hash"}."""
        try:
            with open(os.path.join(self._folder(path), "index.json"), encoding="utf-8") as handle:
                return json.load(handle)["versions"]
        except (OSError, ValueError, KeyError):
            return []

    def add(self, path: str, data: bytes) -> None:
        if len(data) > MAX_FILE_BYTES:
            return
        versions = self.versions(path)
        fingerprint = digest(data)
        if versions and versions[-1]["hash"] == fingerprint:
            return
        folder = self._folder(path)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        version = f"{time.time_ns()}"
        write_atomic(os.path.join(folder, version + ".gz"), gzip.compress(data, 5))
        versions.append({"id": version, "time": time.time(), "size": len(data),
                         "hash": fingerprint})
        for old in versions[:-MAX_VERSIONS]:
            try:
                os.remove(os.path.join(folder, old["id"] + ".gz"))
            except OSError:
                pass
        index = {"path": path, "versions": versions[-MAX_VERSIONS:]}
        write_atomic(os.path.join(folder, "index.json"), json.dumps(index).encode("utf-8"))

    def read(self, path: str, version: str) -> bytes:
        with gzip.open(os.path.join(self._folder(path), version + ".gz"), "rb") as handle:
            return handle.read()
