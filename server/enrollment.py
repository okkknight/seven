import hmac
import os
import secrets

from .web_auth import LOCAL

setting = os.getenv('AGENT_ENROLLMENT_SECRET', '')
if (setting and len(setting) < 32) or (not setting and not LOCAL):
    raise RuntimeError('Configure a stable AGENT_ENROLLMENT_SECRET of at least 32 characters')
KEY = setting.encode() if setting else secrets.token_bytes(32)
PREFIX = 'runner-v1.'


def issue_ticket() -> str:
    body = PREFIX + secrets.token_urlsafe(24)
    return body + '.' + hmac.digest(KEY, body.encode(), 'sha256').hex()


def valid_ticket(ticket: str) -> bool:
    if not ticket.startswith(PREFIX) or len(ticket) != len(PREFIX) + 32 + 1 + 64:
        return False
    body, signature = ticket.rsplit('.', 1)
    expected = hmac.digest(KEY, body.encode(), 'sha256').hex()
    return hmac.compare_digest(signature.encode(), expected.encode())
