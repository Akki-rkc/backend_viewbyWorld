"""Email delivery through Resend's HTTPS API.

Render Free services cannot open SMTP connections, so this backend sends mail
over HTTPS while keeping Django's standard ``send_mail`` call sites unchanged.
"""

import base64
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.core.mail.backends.base import BaseEmailBackend


RESEND_ENDPOINT = "https://api.resend.com/emails"


class ResendEmailBackend(BaseEmailBackend):
    """Send Django email messages using the Resend email API."""

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        from django.conf import settings

        self.api_key = settings.RESEND_API_KEY
        self.timeout = settings.RESEND_TIMEOUT

    @staticmethod
    def _attachment_payload(attachment):
        if isinstance(attachment, tuple):
            filename, content, content_type = (*attachment, None)[:3]
        else:
            filename = attachment.get_filename() or "attachment"
            content = attachment.get_payload(decode=True)
            content_type = attachment.get_content_type()
        if isinstance(content, str):
            content = content.encode()
        if content is None:
            return None
        result = {"filename": filename, "content": base64.b64encode(content).decode("ascii")}
        if content_type:
            result["content_type"] = content_type
        return result

    def _payload(self, message):
        payload = {
            "from": message.from_email,
            "to": list(message.to),
            "subject": message.subject,
        }
        if message.cc:
            payload["cc"] = list(message.cc)
        if message.bcc:
            payload["bcc"] = list(message.bcc)
        if message.reply_to:
            payload["reply_to"] = list(message.reply_to)

        if message.content_subtype == "html":
            payload["html"] = message.body
        else:
            payload["text"] = message.body

        for alternative in getattr(message, "alternatives", ()):
            if alternative.mimetype == "text/html":
                payload["html"] = alternative.content
                break

        attachments = [self._attachment_payload(item) for item in message.attachments]
        attachments = [item for item in attachments if item is not None]
        if attachments:
            payload["attachments"] = attachments
        return payload

    def _send(self, message):
        if not self.api_key:
            raise RuntimeError("RESEND_API_KEY is not configured.")
        payload = json.dumps(self._payload(message)).encode("utf-8")
        request = Request(
            RESEND_ENDPOINT,
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return 200 <= response.status < 300
        except HTTPError as error:
            # Avoid logging provider response bodies, which can contain recipient data.
            raise RuntimeError(f"Resend rejected the email (HTTP {error.code}).") from error
        except (TimeoutError, URLError, OSError) as error:
            raise RuntimeError("Could not connect to the email provider over HTTPS.") from error

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        sent = 0
        for message in email_messages:
            try:
                if self._send(message):
                    sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
        return sent
