"""Cliente mínimo de la API de pey (CoDi), solo con la biblioteca estándar.

La API de pey no tiene llave de idempotencia: un POST nunca se reintenta solo.
Si falla la red, el error lo dice (``outcome_unknown``) y el webhook o el
barrido ligan el pago después por ``metadata.chargeId``.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

MIN_EXPIRATION_SECONDS = 360
MAX_AMOUNT = Decimal("1000000")
DEFAULT_TIMEOUT_SECONDS = 20
_PHONE = re.compile(r"^\d{10}$")


class PeyError(Exception):
    """Error de pey o de la conexión con pey."""

    def __init__(self, message: str, *, kind: str = "UNKNOWN", status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.status = status

    @property
    def outcome_unknown(self) -> bool:
        """Falló la red o venció el tiempo: el cobro pudo haberse creado o no."""
        return self.kind in ("TIMEOUT", "NETWORK_ERROR")

    @property
    def bad_credentials(self) -> bool:
        return self.status in (401, 403)


Transport = Callable[[urllib.request.Request, float], tuple[int, bytes]]


def _urllib_transport(request: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (URL fija de pey)
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


@dataclass
class PeyClient:
    api_key: str
    base_url: str = "https://api.pey.mx"
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    transport: Transport = _urllib_transport

    # --- Lecturas -----------------------------------------------------------

    def verify_api_key(self) -> None:
        """Comprueba la API key sin cobrar nada. PeyError 401/403 si no sirve."""
        self._request("GET", "/transaction/api-key")

    def get_transaction(self, transaction_id: str) -> dict[str, Any]:
        """La fuente de verdad de un push: status PENDING | PAID."""
        return self._request("GET", f"/transaction/{_quote(transaction_id)}")

    def list_qr_transactions(self, qr_id: str) -> list[dict[str, Any]]:
        """Pagos recibidos por un QR (la primera página, 20, basta)."""
        page = self._request("GET", f"/transaction/codi/qr/{_quote(qr_id)}")
        return list(page.get("items") or [])

    def get_payment_link(self, link_id: str) -> dict[str, Any]:
        return self._request("GET", f"/payment-link/{_quote(link_id)}")

    # --- Cobros -------------------------------------------------------------

    def create_push(self, *, amount: Decimal, phone: str, concept: str, expiration: int,
                    metadata: dict[str, Any]) -> dict[str, Any]:
        """POST /codi/pn: la solicitud llega a la app del banco del cliente."""
        _assert_amount(amount)
        if not _PHONE.match(phone):
            raise PeyError("El celular debe tener 10 dígitos, sin +52", kind="INVALID_PARAMETER")
        _assert_expiration(expiration)
        return self._request("POST", "/codi/pn", {
            "amount": float(amount), "phoneNumber": phone, "concept": concept,
            "expiration": expiration, "metadata": metadata,
        })

    def create_qr(self, *, amount: Decimal, concept: str, expiration: int,
                  metadata: dict[str, Any]) -> dict[str, Any]:
        """POST /codi/qr. Siempre con expiración: un QR sin ella se puede pagar varias veces."""
        _assert_amount(amount)
        _assert_expiration(expiration)
        return self._request("POST", "/codi/qr", {
            "amount": float(amount), "concept": concept, "expiration": expiration,
            "generateImage": False, "metadata": metadata,
        })

    def create_payment_link(self, *, amount: Decimal, success_url: str, back_url: str,
                            reference: str, metadata: dict[str, Any]) -> dict[str, Any]:
        """POST /payment-link/create: página de pago hospedada por pey (CoDi o tarjeta)."""
        _assert_amount(amount)
        for url in (success_url, back_url):
            if not url.startswith("https://"):
                raise PeyError("Las URLs de regreso deben ser HTTPS", kind="INVALID_PARAMETER")
        return self._request("POST", "/payment-link/create", {
            "amount": float(amount), "successUrl": success_url, "backUrl": back_url,
            "clientReferenceId": reference, "hasTip": False, "metadata": metadata,
        })

    # --- HTTP ---------------------------------------------------------------

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(f"{self.base_url.rstrip('/')}{path}", data=data,
                                         headers=headers, method=method)
        try:
            status, raw = self.transport(request, self.timeout)
        except TimeoutError as error:
            raise PeyError(f"pey no respondió a tiempo ({method} {path})", kind="TIMEOUT") from error
        except OSError as error:
            raise PeyError(f"No se pudo conectar con pey ({method} {path}): {error}",
                           kind="NETWORK_ERROR") from error

        try:
            payload = json.loads(raw) if raw else {}
        except ValueError:
            payload = None
        if status >= 400:
            info = (payload or {}).get("error") or {} if isinstance(payload, dict) else {}
            raise PeyError(info.get("message") or f"pey respondió HTTP {status}",
                           kind=info.get("type") or "UNKNOWN", status=status)
        if not isinstance(payload, dict):
            raise PeyError(f"pey respondió algo que no es JSON ({method} {path})",
                           kind="INVALID_RESPONSE", status=status)
        return payload


def _quote(value: str) -> str:
    from urllib.parse import quote
    return quote(value, safe="")


def _assert_amount(amount: Decimal) -> None:
    if not (Decimal("0") < amount <= MAX_AMOUNT) or amount != amount.quantize(Decimal("0.01")):
        raise PeyError("El monto debe ser mayor a 0, máximo 1,000,000 y con 2 decimales",
                       kind="INVALID_AMOUNT")


def _assert_expiration(seconds: int) -> None:
    if seconds < MIN_EXPIRATION_SECONDS:
        raise PeyError(f"La expiración mínima es de {MIN_EXPIRATION_SECONDS} segundos",
                       kind="INVALID_PARAMETER")
