"""Vérification des webhooks Money-Pulse.

En-tête ``X-MoneyPulse-Signature`` = HMAC-SHA256 hexadécimal du corps BRUT,
avec le secret du webhook (tableau de bord). Passez toujours le corps brut
reçu (``request.body`` sous Django, ``await request.body()`` sous FastAPI),
jamais un dictionnaire re-sérialisé. Pour ignorer une livraison déjà traitée,
mémorisez l'en-tête ``X-MoneyPulse-Delivery-Id``.
"""
import hashlib
import hmac
import json
import re
from typing import Any, Dict, Optional, Union

from .errors import MoneyPulseError

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")

RawBody = Union[bytes, bytearray, str]


def _as_bytes(raw: RawBody) -> bytes:
    if isinstance(raw, str):
        return raw.encode("utf-8")
    return bytes(raw)


def verify_signature(raw_body: RawBody, signature: Optional[str], secret: str) -> bool:
    """True si la signature correspond (comparaison à temps constant)."""
    if not secret or not signature or not isinstance(signature, str):
        return False
    sig = signature.strip()
    if not _HEX64.match(sig):
        return False
    expected = hmac.new(secret.encode("utf-8"), _as_bytes(raw_body), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig.lower())


def construct_event(raw_body: RawBody, signature: Optional[str], secret: str) -> Dict[str, Any]:
    """Vérifie la signature puis renvoie l'événement ``{event, created, data}``."""
    if not verify_signature(raw_body, signature, secret):
        raise MoneyPulseError("Invalid webhook signature", "invalid_signature", 400)
    try:
        event = json.loads(_as_bytes(raw_body).decode("utf-8"))
    except ValueError:
        raise MoneyPulseError("Invalid webhook payload", "invalid_payload", 400) from None
    if not isinstance(event, dict):
        raise MoneyPulseError("Invalid webhook payload", "invalid_payload", 400)
    return event
