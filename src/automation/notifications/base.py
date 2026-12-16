from typing import Protocol

from .models import Notification


class Notifier(Protocol):
    def send(self, notification: Notification) -> None: ...
