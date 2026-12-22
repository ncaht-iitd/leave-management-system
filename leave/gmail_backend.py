"""
Sends email through Gmail's web API over HTTPS.

Render's free plan blocks the usual email ports (25, 465, 587), so plain SMTP
does not work there. This backend uses ordinary HTTPS instead, from the Gmail
account you connect once with `python manage.py gmail_connect`.
"""
import base64
import threading
import time

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"

_lock = threading.Lock()
_cached = {"token": None, "expires": 0.0}


class GmailError(Exception):
    pass


def access_token() -> str:
    with _lock:
        if _cached["token"] and time.time() < _cached["expires"] - 60:
            return _cached["token"]
        resp = requests.post(
            TOKEN_URL,
            data={
                "client_id": settings.GMAIL_CLIENT_ID,
                "client_secret": settings.GMAIL_CLIENT_SECRET,
                "refresh_token": settings.GMAIL_REFRESH_TOKEN,
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
        if resp.status_code != 200:
            raise GmailError(
                f"Gmail sign-in failed ({resp.status_code}): {resp.text[:300]}. "
                "The Gmail connection may have been revoked or expired; run `python manage.py gmail_connect` again."
            )
        data = resp.json()
        _cached["token"] = data["access_token"]
        _cached["expires"] = time.time() + int(data.get("expires_in", 3600))
        return _cached["token"]


class GmailAPIBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            try:
                raw = base64.urlsafe_b64encode(message.message().as_bytes()).decode()
                resp = requests.post(
                    SEND_URL,
                    headers={"Authorization": f"Bearer {access_token()}"},
                    json={"raw": raw},
                    timeout=30,
                )
                if resp.status_code >= 300:
                    raise GmailError(f"Gmail refused the email ({resp.status_code}): {resp.text[:300]}")
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
        return sent
