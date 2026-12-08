"""Reglas del negocio: tiendas, cobros, confirmación con pey y avisos a la tienda.

Regla de oro: un cobro solo pasa a pagado cuando la API de pey lo confirma
(GET a la transacción, al QR o a la liga). Ni el webhook ni la tienda bastan
por sí solos: el webhook solo dice "revisa este".
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping

from . import signature
from .models import EXPIRED, FINAL, METHODS, PAID, PENDING, REVIEW, Charge, Store
from .pey import PeyClient, PeyError
from .repo import Conflict, Repo
from .vault import Vault

DEFAULT_EXPIRATION = 15 * 60          # QR y push: 15 minutos para pagar
LINK_EXPIRATION = 24 * 3600           # la liga de pago dura un día
EXPIRY_GRACE = 2 * 60                 # antes de darlo por vencido se pregunta a pey una última vez
REFRESH_EVERY = 10                    # a lo más una consulta a pey cada 10 s por cobro
NOTIFY_TIMEOUT = 5
_ORDER_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
_IDEM_KEY = re.compile(r"^[A-Za-z0-9_\-:.]{1,100}$")

PeyFactory = Callable[[str], PeyClient]
Notifier = Callable[[str, dict[str, Any]], bool]


class ApiProblem(Exception):
    """Error que se le puede mostrar a quien llama, con su código HTTP."""

    def __init__(self, status: int, message: str, code: str = "invalid_request"):
        super().__init__(message)
        self.status = status
        self.code = code


def post_json(url: str, payload: dict[str, Any]) -> bool:
    """Avisa a la tienda. Basta con que responda 2xx; el aviso no lleva nada secreto."""
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "pey-codi-woocommerce/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=NOTIFY_TIMEOUT) as response:  # noqa: S310
            return 200 <= response.status < 300
    except OSError:
        return False


def _now_iso(now: float) -> str:
    return datetime.fromtimestamp(now, tz=timezone.utc).isoformat(timespec="seconds")


def hash_token(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


@dataclass
class CodiService:
    repo: Repo
    vault: Vault
    pey_factory: PeyFactory
    notifier: Notifier = post_json
    clock: Callable[[], float] = time.time
    allow_http_callbacks: bool = False
    log: Callable[[str], None] = print
    _pey_cache: dict[str, PeyClient] = field(default_factory=dict)

    # ------------------------------------------------------------------ tiendas

    def register_store(self, api_key: str, name: str, callback_url: str) -> tuple[Store, str]:
        """Da de alta una tienda. Comprueba la API key con pey antes de guardarla."""
        api_key = (api_key or "").strip()
        name = (name or "").strip()[:120]
        if not api_key:
            raise ApiProblem(400, "Falta la API key de pey")
        if not name:
            raise ApiProblem(400, "Falta el nombre de la tienda")
        self._check_callback(callback_url)
        try:
            self.pey_factory(api_key).verify_api_key()
        except PeyError as error:
            if error.bad_credentials:
                raise ApiProblem(400, "pey no reconoce esa API key", "bad_api_key") from error
            raise ApiProblem(502, "No pudimos comprobar la API key con pey; intenta de nuevo",
                             "pey_unavailable") from error

        store_id = secrets.token_hex(8)
        secret = secrets.token_urlsafe(32)
        store = Store(store_id=store_id, name=name, callback_url=callback_url,
                      token_hash=hash_token(secret), api_key_box=self.vault.seal(api_key, store_id),
                      created_at=_now_iso(self.clock()))
        self.repo.put_store(store)
        self.log(f"tienda {store_id} registrada")
        return store, f"st_{store_id}.{secret}"

    def authenticate(self, authorization: str | None) -> Store:
        """``Authorization: Bearer st_<id>.<secreto>``. Mismo error para todo, sin pistas."""
        denied = ApiProblem(401, "Token inválido", "unauthorized")
        if not authorization or not authorization.startswith("Bearer st_"):
            raise denied
        store_id, _, secret = authorization[len("Bearer st_"):].partition(".")
        store = self.repo.get_store(store_id) if store_id and secret else None
        if store is None or not hmac.compare_digest(store.token_hash, hash_token(secret)):
            raise denied
        return store

    def authenticate_reader(self, authorization: str | None) -> tuple[Store, bool]:
        """Como authenticate, pero también acepta el código de solo lectura (``lk_``).

        Devuelve (tienda, solo_lectura).
        """
        if authorization and authorization.startswith("Bearer lk_"):
            store_id, _, secret = authorization[len("Bearer lk_"):].partition(".")
            store = self.repo.get_store(store_id) if store_id and secret else None
            if store is None or not store.link_hash or not hmac.compare_digest(store.link_hash, hash_token(secret)):
                raise ApiProblem(401, "Token inválido", "unauthorized")
            return store, True
        return self.authenticate(authorization), False

    def create_link(self, store: Store) -> str:
        """Nuevo código de solo lectura para otra app. Reemplaza al anterior (que deja de servir)."""
        secret = secrets.token_urlsafe(32)
        store.link_hash = hash_token(secret)
        store.linked_at = _now_iso(self.clock())
        self.repo.save_store(store)
        self.log(f"tienda {store.store_id}: nuevo código de solo lectura")
        return f"lk_{store.store_id}.{secret}"

    def revoke_link(self, store: Store) -> None:
        store.link_hash = None
        store.linked_at = None
        self.repo.save_store(store)

    def list_charges(self, store: Store, query: Mapping[str, str]) -> list[Charge]:
        """Los cobros más recientes de la tienda. Con status=pending, solo los que todavía se pueden pagar."""
        status = query.get("status")
        method = query.get("method")
        if status not in (None, PENDING, *FINAL):
            raise ApiProblem(400, "status inválido")
        if method not in (None, *METHODS):
            raise ApiProblem(400, "method inválido")
        try:
            limit = max(1, min(int(query.get("limit") or 50), 100))
        except ValueError as error:
            raise ApiProblem(400, "limit debe ser un número") from error
        now = self.clock()
        found = []
        for charge in self.repo.list_by_store(store.store_id, 200):
            if status and charge.status != status:
                continue
            if method and charge.method != method:
                continue
            if status == PENDING and charge.expires_at <= now:
                continue
            found.append(charge)
            if len(found) >= limit:
                break
        return found

    def update_store(self, store: Store, body: Mapping[str, Any]) -> Store:
        if "callbackUrl" in body:
            self._check_callback(str(body["callbackUrl"]))
            store.callback_url = str(body["callbackUrl"])
        if "name" in body and str(body["name"]).strip():
            store.name = str(body["name"]).strip()[:120]
        if "webhookSecret" in body:
            secret = str(body["webhookSecret"] or "").strip()
            if secret:
                try:
                    signature.sign(secret, "prueba", 0, b"")
                except signature.InvalidWebhook as error:
                    raise ApiProblem(400, "El secreto del webhook debe empezar con whsec_",
                                     "bad_webhook_secret") from error
                store.webhook_secret_box = self.vault.seal(secret, store.store_id)
            else:
                store.webhook_secret_box = None
            store.last_webhook_rejection = None
        if "apiKey" in body and str(body["apiKey"]).strip():
            api_key = str(body["apiKey"]).strip()
            try:
                self.pey_factory(api_key).verify_api_key()
            except PeyError as error:
                raise ApiProblem(400, "pey no reconoce esa API key", "bad_api_key") from error
            store.api_key_box = self.vault.seal(api_key, store.store_id)
            self._pey_cache.pop(store.store_id, None)
        self.repo.save_store(store)
        return store

    def store_view(self, store: Store, webhook_base: str) -> dict[str, Any]:
        return {
            "storeId": store.store_id,
            "name": store.name,
            "callbackUrl": store.callback_url,
            "webhookUrl": f"{webhook_base.rstrip('/')}/webhooks/pey/{store.store_id}",
            "webhookConfigured": store.webhook_configured,
            "lastWebhookAt": store.last_webhook_at,
            "lastWebhookRejection": store.last_webhook_rejection,
            "linked": store.link_hash is not None,
            "linkedAt": store.linked_at,
        }

    def _check_callback(self, url: str) -> None:
        if url.startswith("https://"):
            return
        if self.allow_http_callbacks and url.startswith("http://"):
            return
        raise ApiProblem(400, "La URL de avisos de la tienda debe ser HTTPS")

    def _pey(self, store: Store) -> PeyClient:
        client = self._pey_cache.get(store.store_id)
        if client is None:
            client = self.pey_factory(self.vault.open(store.api_key_box, store.store_id))
            self._pey_cache[store.store_id] = client
        return client

    # ------------------------------------------------------------------ cobros

    def create_charge(self, store: Store, body: Mapping[str, Any], idempotency_key: str | None) -> tuple[Charge, bool]:
        """Crea el cobro en pey. Devuelve (cobro, nuevo). Con la misma llave devuelve el mismo cobro."""
        order_id = str(body.get("orderId") or "")
        if not _ORDER_ID.match(order_id):
            raise ApiProblem(400, "orderId debe tener de 1 a 64 letras, números, - o _")
        method = str(body.get("method") or "")
        if method not in METHODS:
            raise ApiProblem(400, "method debe ser qr, push o link")
        try:
            amount = Decimal(str(body.get("amount")))
        except (InvalidOperation, ValueError) as error:
            raise ApiProblem(400, "amount debe ser un número, p. ej. \"149.90\"") from error
        if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
            raise ApiProblem(400, "amount debe ser mayor a 0 y con máximo 2 decimales")
        concept = (str(body.get("concept") or f"Pedido {order_id}"))[:40]
        if idempotency_key is not None and not _IDEM_KEY.match(idempotency_key):
            raise ApiProblem(400, "Idempotency-Key inválida")

        charge_id = secrets.token_hex(10)
        if idempotency_key:
            existing = self.repo.claim_idempotency(store.store_id, idempotency_key, charge_id)
            if existing:
                found = self.repo.get_charge(existing)
                if found and found.store_id == store.store_id:
                    return found, False
                raise ApiProblem(409, "Ese cobro todavía se está creando; intenta en un momento", "in_progress")

        now = self.clock()
        charge = Charge(charge_id=charge_id, store_id=store.store_id, order_id=order_id,
                        amount=f"{amount:.2f}", method=method, concept=concept, status=PENDING,
                        created_at=_now_iso(now),
                        expires_at=int(now) + (LINK_EXPIRATION if method == "link" else DEFAULT_EXPIRATION))
        metadata = {"chargeId": charge_id, "orderId": order_id, "store": store.store_id}
        pey = self._pey(store)
        try:
            if method == "push":
                phone = re.sub(r"\D", "", str(body.get("phone") or ""))[-10:]
                if len(phone) != 10:
                    raise ApiProblem(400, "Para cobrar por push hace falta un celular de 10 dígitos")
                result = pey.create_push(amount=amount, phone=phone, concept=concept,
                                         expiration=DEFAULT_EXPIRATION, metadata=metadata)
                charge.pey_ref = result["transactionId"]
                charge.phone_last4 = phone[-4:]
            elif method == "qr":
                result = pey.create_qr(amount=amount, concept=concept, expiration=DEFAULT_EXPIRATION,
                                       metadata=metadata)
                charge.pey_ref = result["id"]
                charge.qr_string = result["qrString"]
            else:
                success_url, back_url = str(body.get("successUrl") or ""), str(body.get("backUrl") or "")
                if not (success_url.startswith("https://") and back_url.startswith("https://")):
                    raise ApiProblem(400, "La liga de pago necesita successUrl y backUrl con HTTPS")
                result = pey.create_payment_link(amount=amount, success_url=success_url, back_url=back_url,
                                                 reference=charge_id, metadata=metadata)
                charge.pey_ref = result["id"]
                charge.link_url = result["url"]
        except PeyError as error:
            if idempotency_key and not error.outcome_unknown:
                # pey lo rechazó con seguridad: se puede volver a intentar con la misma llave.
                self.repo.release_idempotency(store.store_id, idempotency_key)
            if error.bad_credentials:
                raise ApiProblem(502, "pey rechazó la API key de la tienda", "bad_api_key") from error
            if error.outcome_unknown:
                raise ApiProblem(504, "pey no respondió a tiempo; revisa el pedido antes de reintentar",
                                 "pey_timeout") from error
            raise ApiProblem(422, str(error), "pey_rejected") from error
        except ApiProblem:
            if idempotency_key:
                self.repo.release_idempotency(store.store_id, idempotency_key)
            raise

        self.repo.put_charge(charge)
        self.log(f"cobro {charge_id} ({method}) creado para la tienda {store.store_id}, pedido {order_id}")
        return charge, True

    def get_charge(self, store: Store, charge_id: str) -> Charge:
        charge = self.repo.get_charge(charge_id)
        if charge is None or charge.store_id != store.store_id:
            raise ApiProblem(404, "No existe ese cobro", "not_found")
        if charge.status == PENDING and self._due_for_check(charge):
            charge = self.refresh(charge, store)
        return charge

    def _due_for_check(self, charge: Charge) -> bool:
        return charge.last_checked_at is None or self.clock() - charge.last_checked_at >= REFRESH_EVERY

    def refresh(self, charge: Charge, store: Store | None = None, *, final_check: bool = False) -> Charge:
        """Pregunta a pey por el cobro y lo marca pagado (o vencido) si corresponde."""
        if charge.status != PENDING or not charge.pey_ref:
            return charge
        store = store or self.repo.get_store(charge.store_id)
        if store is None:
            return charge
        pey = self._pey(store)
        try:
            paid = self._find_payment(pey, charge)
        except PeyError as error:
            self.log(f"cobro {charge.charge_id}: no se pudo consultar a pey: {error}")
            return charge

        now = self.clock()
        charge.last_checked_at = int(now)
        if paid:
            return self._mark_paid(charge, paid)
        if final_check or now > charge.expires_at + EXPIRY_GRACE:
            charge.status = EXPIRED
            charge.notified = False
            try:
                self.repo.save_charge(charge, expected_status=PENDING)
            except Conflict:
                return self.repo.get_charge(charge.charge_id) or charge
            self.log(f"cobro {charge.charge_id} vencido")
            self.notify(charge, store)
            return charge
        self.repo.save_charge(charge)
        return charge

    @staticmethod
    def _find_payment(pey: PeyClient, charge: Charge) -> dict[str, Any] | None:
        """El pago confirmado por pey: {transactionId, amount, datePaid, trackingKey} o None."""
        if charge.method == "push":
            tx = pey.get_transaction(charge.pey_ref or "")
            return _payment(tx) if tx.get("status") == "PAID" else None
        if charge.method == "qr":
            for tx in pey.list_qr_transactions(charge.pey_ref or ""):
                if tx.get("status") == "PAID":
                    return _payment(tx)
            return None
        link = pey.get_payment_link(charge.pey_ref or "")
        if link.get("status") != "paid" or not link.get("transactions"):
            return None
        tx = link["transactions"][0]
        return {"transactionId": tx.get("transactionId"), "amount": tx.get("amount"),
                "datePaid": tx.get("datePaid"), "trackingKey": (tx.get("metadata") or {}).get("trackingKey")}

    def _mark_paid(self, charge: Charge, payment: dict[str, Any]) -> Charge:
        paid_amount = Decimal(str(payment.get("amount") or "0")).quantize(Decimal("0.01"))
        charge.status = PAID if paid_amount == Decimal(charge.amount) else REVIEW
        charge.paid_amount = f"{paid_amount:.2f}"
        charge.transaction_id = payment.get("transactionId")
        charge.tracking_key = payment.get("trackingKey")
        date_paid = payment.get("datePaid")
        charge.paid_at = _now_iso(float(date_paid) if date_paid else self.clock())
        charge.notified = False
        try:
            self.repo.save_charge(charge, expected_status=PENDING)
        except Conflict:
            return self.repo.get_charge(charge.charge_id) or charge
        self.log(f"cobro {charge.charge_id} -> {charge.status} ({charge.paid_amount})")
        self.notify(charge)
        return charge

    def notify(self, charge: Charge, store: Store | None = None) -> None:
        """Avisa a la tienda que el cobro cambió. Si falla, el barrido lo reintenta."""
        if charge.status not in FINAL or charge.notified:
            return
        store = store or self.repo.get_store(charge.store_id)
        if store is None:
            return
        ok = self.notifier(store.callback_url, {"event": "charge.updated", "chargeId": charge.charge_id,
                                                "orderId": charge.order_id, "status": charge.status})
        if ok:
            charge.notified = True
            self.repo.save_charge(charge)
        else:
            self.log(f"cobro {charge.charge_id}: la tienda no respondió al aviso; se reintenta en el barrido")

    # ------------------------------------------------------------------ webhooks

    def handle_webhook(self, store_id: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, str]:
        """Devuelve (código HTTP, resultado). Un 5xx hace que pey reintente."""
        store = self.repo.get_store(store_id)
        if store is None:
            return 404, "unknown_store"
        if not store.webhook_secret_box:
            return 503, "no_secret"
        try:
            webhook_id, event = signature.verify(self.vault.open(store.webhook_secret_box, store_id),
                                                 body, headers, now=self.clock())
        except signature.InvalidWebhook as error:
            store.last_webhook_rejection = error.code
            self.repo.save_store(store)
            self.log(f"webhook rechazado para la tienda {store_id}: {error}")
            return 401, "invalid_signature"

        if self.repo.webhook_seen(store_id, webhook_id):
            return 200, "duplicate"
        store.last_webhook_at = _now_iso(self.clock())
        store.last_webhook_rejection = None
        self.repo.save_store(store)

        result = self._process_event(store, event)
        if result == "not_yet_paid":
            # pey avisó antes de que su API lo vea pagado: que lo reintente.
            return 409, result
        self.repo.remember_webhook(store_id, webhook_id)
        self.log(f"webhook {webhook_id} {event.get('type')} -> {result}")
        return 200, result

    def _process_event(self, store: Store, event: dict[str, Any]) -> str:
        kind = event.get("type")
        if kind == "codi.pn.payment_received":
            ref = event.get("transactionId")
        elif kind == "codi.qr.payment_received":
            ref = event.get("codiQrId")
        elif kind == "payment_link.status_updated":
            if event.get("status") != "paid":
                return "ignored"
            ref = event.get("paymentLinkId")
        else:
            return "ignored"

        charge = self.repo.find_by_ref(ref) if ref else None
        if charge is None:
            charge_id = ((event.get("metadata") or {}).get("externalMetadata") or {}).get("chargeId")
            charge = self.repo.get_charge(str(charge_id)) if charge_id else None
        if charge is None or charge.store_id != store.store_id:
            return "unknown_charge"
        if charge.status != PENDING:
            return f"already_{charge.status}"
        charge = self.refresh(charge, store)
        return charge.status if charge.status != PENDING else "not_yet_paid"

    # ------------------------------------------------------------------ barrido

    def sweep(self, limit: int = 200, budget_seconds: float = 50) -> dict[str, int]:
        """Cada minuto: revisa con pey lo pendiente y reintenta avisos a tiendas."""
        started = self.clock()
        counts = {"checked": 0, "paid": 0, "expired": 0, "notified": 0}
        for charge in self.repo.list_sweep(limit):
            if self.clock() - started > budget_seconds:
                break
            if charge.status == PENDING:
                if not self._due_for_check(charge):
                    continue
                counts["checked"] += 1
                after = self.refresh(charge)
                if after.status in (PAID, REVIEW):
                    counts["paid"] += 1
                elif after.status == EXPIRED:
                    counts["expired"] += 1
            elif not charge.notified:
                self.notify(charge)
                counts["notified"] += 1
        return counts


def _payment(tx: dict[str, Any]) -> dict[str, Any]:
    return {"transactionId": tx.get("id"), "amount": tx.get("amount"), "datePaid": tx.get("datePaid"),
            "trackingKey": (tx.get("metadata") or {}).get("trackingKey")}
