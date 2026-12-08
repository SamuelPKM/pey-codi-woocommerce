"""Verificación de webhooks de pey (formato Standard Webhooks).

Se firma ``{webhook-id}.{webhook-timestamp}.{cuerpo crudo}`` con HMAC-SHA256 y
la llave en base64 que va después de ``whsec_``. El header ``webhook-signature``
trae una o varias firmas ``v1,<base64>`` separadas por espacio (rotación de
secretos). Se verifica sobre los bytes exactos que llegaron, nunca sobre el
JSON re-serializado, y se rechaza un timestamp de más de 5 minutos (anti-replay).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from typing import Any, Mapping

TOLERANCE_SECONDS = 5 * 60


class InvalidWebhook(Exception):
    """El aviso no pasó la verificación. ``code`` dice por qué, en una palabra."""

    def __init__(self, reason: str, code: str):
        super().__init__(reason)
        self.code = code


def sign(secret: str, msg_id: str, timestamp: int, body: bytes) -> str:
    """La firma que pey pondría (sirve para las pruebas y el simulador)."""
    digest = hmac.new(_key(secret), f"{msg_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def verify(secret: str, body: bytes, headers: Mapping[str, str], now: float | None = None) -> tuple[str, dict[str, Any]]:
    """Devuelve (webhook-id, evento). Lanza InvalidWebhook si algo no cuadra."""
    msg_id = headers.get("webhook-id")
    raw_ts = headers.get("webhook-timestamp")
    signatures = headers.get("webhook-signature")
    if not msg_id or not raw_ts or not signatures:
        raise InvalidWebhook("faltan headers de Standard Webhooks", "malformed")
    try:
        timestamp = int(raw_ts)
    except ValueError as error:
        raise InvalidWebhook("webhook-timestamp no es un número", "malformed") from error

    current = time.time() if now is None else now
    if abs(current - timestamp) > TOLERANCE_SECONDS:
        raise InvalidWebhook("el timestamp tiene más de 5 minutos", "timestamp")

    expected = sign(secret, msg_id, timestamp, body).split(",", 1)[1]
    for candidate in signatures.split(" "):
        version, _, value = candidate.partition(",")
        if version == "v1" and hmac.compare_digest(value, expected):
            break
    else:
        raise InvalidWebhook("la firma no coincide", "signature")

    try:
        event = json.loads(body)
    except ValueError as error:
        raise InvalidWebhook("el cuerpo no es JSON", "malformed") from error
    if not isinstance(event, dict):
        raise InvalidWebhook("el cuerpo no es un objeto", "malformed")
    return msg_id, event


def _key(secret: str) -> bytes:
    raw = secret[len("whsec_"):] if secret.startswith("whsec_") else secret
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as error:
        raise InvalidWebhook("el secreto del webhook no es whsec_ + base64", "no_secret") from error
