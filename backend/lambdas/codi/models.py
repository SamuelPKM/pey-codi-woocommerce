"""Tiendas y cobros. Los montos viajan como texto ("149.90") para no perder centavos."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

METHODS = ("qr", "push", "link")

# Estados de un cobro. "review": pey dice pagado pero el monto no coincide
# (la tienda lo revisa a mano; el pedido queda en espera, no se marca pagado).
PENDING, PAID, EXPIRED, REVIEW = "pending", "paid", "expired", "review"
FINAL = (PAID, EXPIRED, REVIEW)


@dataclass
class Store:
    store_id: str
    name: str
    callback_url: str
    token_hash: str
    api_key_box: str
    created_at: str
    webhook_secret_box: str | None = None
    last_webhook_at: str | None = None
    last_webhook_rejection: str | None = None
    # Código de solo lectura para otra app (p. ej. Cóbrale): ve los cobros, no crea ni cambia nada.
    link_hash: str | None = None
    linked_at: str | None = None

    @property
    def webhook_configured(self) -> bool:
        return self.webhook_secret_box is not None

    def to_item(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @classmethod
    def from_item(cls, item: dict[str, Any]) -> "Store":
        return cls(**{k: item.get(k) for k in cls.__dataclass_fields__})


@dataclass
class Charge:
    charge_id: str
    store_id: str
    order_id: str
    amount: str
    method: str
    concept: str
    status: str
    created_at: str
    expires_at: int
    pey_ref: str | None = None
    qr_string: str | None = None
    link_url: str | None = None
    phone_last4: str | None = None
    paid_at: str | None = None
    paid_amount: str | None = None
    transaction_id: str | None = None
    tracking_key: str | None = None
    last_checked_at: int | None = None
    notified: bool = False
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def needs_sweep(self) -> bool:
        """Pendiente, o ya terminó pero la tienda todavía no se enteró."""
        return self.status == PENDING or not self.notified

    def to_item(self) -> dict[str, Any]:
        item = {k: v for k, v in asdict(self).items() if v is not None and v != {}}
        if self.needs_sweep:
            item["sweep"] = "1"
        return item

    @classmethod
    def from_item(cls, item: dict[str, Any]) -> "Charge":
        values = {k: item.get(k) for k in cls.__dataclass_fields__ if k in item}
        for key in ("expires_at", "last_checked_at"):
            if values.get(key) is not None:
                values[key] = int(values[key])
        values.setdefault("extra", {})
        return cls(**values)

    def public(self) -> dict[str, Any]:
        """Lo que ve el plugin. Nunca lleva datos de la tienda ni de pey internos."""
        view: dict[str, Any] = {
            "id": self.charge_id,
            "orderId": self.order_id,
            "status": self.status,
            "method": self.method,
            "amount": self.amount,
            "expiresAt": self.expires_at,
        }
        if self.status == PENDING:
            if self.qr_string:
                view["qrString"] = self.qr_string
            if self.link_url:
                view["linkUrl"] = self.link_url
            if self.phone_last4:
                view["phoneLast4"] = self.phone_last4
        if self.paid_at:
            view["paidAt"] = self.paid_at
            view["paidAmount"] = self.paid_amount
            view["transactionId"] = self.transaction_id
            if self.tracking_key:
                view["trackingKey"] = self.tracking_key
        if self.error:
            view["error"] = self.error
        return view
