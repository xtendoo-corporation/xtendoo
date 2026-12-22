"""Contract ``xtd.feedback/1`` shared by the sender (``xtd_ai``) and the receiver
(``xtd_feedback_server``). Pure Python: see docs/xtd_ai/CONTRATO_SUGERENCIAS.md.
"""

import hashlib
import hmac
import re

SCHEMA = "xtd.feedback/1"
PATH_PING = "/xtd_feedback/v1/ping"
PATH_SUGGESTIONS = "/xtd_feedback/v1/suggestions"
HEADER_TIMESTAMP = "X-XTD-Timestamp"
HEADER_SIGNATURE = "X-XTD-Signature"
CLOCK_SKEW = 300  # seconds

MAX_JSON_BYTES = 512 * 1024  # refused by the receiver
TARGET_JSON_BYTES = 256 * 1024  # the sender trims the oldest messages above this
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 10
MAX_TOTAL_BYTES = 25 * 1024 * 1024
DAILY_LIMIT = 30  # suggestions a day, both ends
MAX_SUGGESTION = 4000
MAX_MESSAGES = 200
MAX_BODY = 20000
MIMETYPES = ("application/pdf", "image/png", "image/jpeg", "image/webp")

CATEGORIES = [
    ("cannot_do", "No puede hacerlo"),
    ("wrong", "Se equivoca"),
    ("idea", "Idea nueva"),
    ("slow_expensive", "Lento o caro"),
    ("other", "Otro"),
]

TOKEN_RE = re.compile(r"xtdfb_([a-z0-9]{8})_([A-Za-z0-9_-]{32,64})")


def attachment_path(ref, sha256):
    return f"{PATH_SUGGESTIONS}/{ref}/attachments/{sha256}"


def sign(token, timestamp, method, path, body=b""):
    """Hex HMAC-SHA256 of the request line, the timestamp and the body digest."""
    digest = hashlib.sha256(body).hexdigest()
    message = f"{timestamp}.{method.upper()}.{path}.{digest}"
    return hmac.new(token.encode(), message.encode(), hashlib.sha256).hexdigest()


def sniff_mimetype(data):
    """Real type from the first bytes, or ``None`` when it is not an allowed one."""
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
