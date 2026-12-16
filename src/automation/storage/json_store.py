"""Atomic local JSON persistence. The scheduler serializes writers."""

import json
import os
import re
import tempfile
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
        serialized = json.dumps(
            value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        ) + "\n"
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
