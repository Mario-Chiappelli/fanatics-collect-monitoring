from dataclasses import dataclass


@dataclass(frozen=True)
class Notification:
    subject: str
    body: str
    html: str | None = None
