"""Atomic local JSON persistence. The scheduler serializes writers."""

import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class JsonStateStore:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()

    def _path(self, key: str) -> Path:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
            raise ValueError("Invalid storage key")
        return self.directory / f"{key}.json"

    def read(self, key: str, default: Any = None) -> Any:
        path = self._path(key)
        if not path.exists():
            return default
        # Do not silently reset corrupted state.
        return json.loads(path.read_text(encoding="utf-8"))

    def write(self, key: str, value: Any) -> None:
        path = self._path(key)
        serialized = (
            json.dumps(
                value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
            )
            + "\n"
        )
        self.directory.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.read_text(encoding="utf-8") == serialized:
            return
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.directory, delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @contextmanager
    def transaction(self, key: str):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._path(key).with_suffix(".lock").open("a+b") as lock:
            # OS releases the lock even when the process exits mid-request.
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
            value = self.read(key, {})
            before = json.dumps(value)
            yield value
            if json.dumps(value) != before:
                self.write(key, value)
