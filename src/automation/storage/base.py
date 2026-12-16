"""Storage contract: a job owns a namespace and can persist a JSON document."""

from typing import Any, Protocol


class StateStore(Protocol):
    def read(self, key: str, default: Any = None) -> Any: ...
    def write(self, key: str, value: Any) -> None: ...
