"""Private JSON documents with conditional writes for shared API reservations."""

import base64
import json
import re
import sys
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol

import httpx

from .json_store import JsonStateStore


class DocumentStore(Protocol):
    def transaction(self, key: str) -> AbstractContextManager[dict[str, Any]]:
        """Commit changed fields on exit or raise on a write conflict."""
        ...


class LocalPrivateStore(JsonStateStore):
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


class PrivateRepoStore:
    """Separate private repo. A stale SHA aborts before any billable request."""

    def __init__(self, http: httpx.Client, repo: str):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise ValueError("Invalid private repository")
        self.http = http
        self.root = f"https://api.github.com/repos/{repo}"
        self.verified = False
        self.unavailable = False

    @contextmanager
    def transaction(self, key: str):
        if self.unavailable:
            raise RuntimeError("Private storage unavailable")
        try:
            with self._document(key) as value:
                yield value
        except httpx.HTTPError:
            # Do not wait through another storage timeout for every candidate.
            self.unavailable = True
            raise

    @contextmanager
    def _document(self, key: str):
        if not self.verified:
            info = self.http.get(self.root).raise_for_status().json()
            if info.get("visibility") != "private" or info.get("private") is not True:
                raise ValueError("Private storage required")
            self.verified = True
        url = f"{self.root}/contents/ppt/{key}.json"
        response = self.http.get(url)
        params: dict[str, Any] = {"message": "Update private tracker state"}
        value = {}
        if response.status_code != 404:
            document = response.raise_for_status().json()
            params["sha"] = document["sha"]
            value = json.loads(base64.b64decode(document["content"]))
        before = json.dumps(value)
        yield value
        if json.dumps(value) != before:
            encoded = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
            params["content"] = base64.b64encode(encoded).decode()
            self.http.put(url, json=params).raise_for_status()
