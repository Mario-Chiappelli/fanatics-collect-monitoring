import smtplib
import ssl
from email.message import EmailMessage

from automation.core.exceptions import AutomationError

from .models import Notification


class EmailNotifier:
    def __init__(self, sender: str, password: str, recipient: str):
        if not all(value.strip() for value in (sender, password, recipient)):
            raise ValueError("Email settings must not be empty")
        self.sender = sender
        self.password = password
        self.recipient = recipient

    def send(self, notification: Notification) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = self.recipient
        message["Subject"] = notification.subject
        message.set_content(notification.body)
        if notification.html:
            message.add_alternative(notification.html, subtype="html")
        try:
            with smtplib.SMTP_SSL(
                "smtp.gmail.com", 465, timeout=30, context=ssl.create_default_context()
            ) as smtp:
                smtp.login(self.sender, self.password)
                refused = smtp.send_message(message)
                if refused:
                    raise AutomationError("Email recipient refused delivery")
        except (OSError, smtplib.SMTPException):
            # SMTP exceptions may include account info. Avoid public log leakage.
            raise AutomationError(
                "Email delivery failed; check SMTP settings"
            ) from None
