from typing import Protocol

from automation.core.context import JobContext


class Job(Protocol):
    def execute(self, context: JobContext) -> None: ...
