"""Piezas de prueba: un pey falso, reloj fijo y el servicio armado en memoria."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lambdas"))

from codi.pey import PeyError  # noqa: E402
from codi.repo import MemoryRepo  # noqa: E402
from codi.service import CodiService  # noqa: E402
from codi.vault import PlainVault  # noqa: E402

GOOD_KEY = "pk_live_buena"
WEBHOOK_SECRET = "whsec_c2VjcmV0by1kZS1wcnVlYmEtMTIzNDU2Nzg5MA=="
NOW = 1_796_000_000.0


class FakePey:
    """Imita las respuestas de pey que usa el servicio. Guarda las llamadas."""

    def __init__(self, api_key: str, world: "World"):
        self.api_key = api_key
        self.world = world

    def _auth(self) -> None:
        if self.api_key != GOOD_KEY:
            raise PeyError("Unauthorized", kind="UNAUTHORIZED", status=401)
        if self.world.fail_next:
            error, self.world.fail_next = self.world.fail_next, None
            raise error

    def verify_api_key(self) -> None:
        self._auth()

    def create_push(self, **kw: Any) -> dict[str, Any]:
        self._auth()
        self.world.calls.append(("push", kw))
        tx = f"tx_{len(self.world.calls)}"
        self.world.transactions[tx] = {"id": tx, "status": "PENDING", "amount": float(kw["amount"])}
        return {"transactionId": tx, "codiId": "0" * 20}

    def create_qr(self, **kw: Any) -> dict[str, Any]:
        self._auth()
        self.world.calls.append(("qr", kw))
        qr = f"qr_{len(self.world.calls)}"
        self.world.qrs[qr] = []
        return {"id": qr, "qrString": '{"TYP":19,"v":{"DEV":"x"}}'}

    def create_payment_link(self, **kw: Any) -> dict[str, Any]:
        self._auth()
        self.world.calls.append(("link", kw))
        link = f"pl_{len(self.world.calls)}"
        self.world.links[link] = {"id": link, "status": "pending", "transactions": []}
        return {"id": link, "url": f"https://pay.pey.mx/{link}"}

    def get_transaction(self, tx: str) -> dict[str, Any]:
        self._auth()
        return self.world.transactions[tx]

    def list_qr_transactions(self, qr: str) -> list[dict[str, Any]]:
        self._auth()
        return self.world.qrs[qr]

    def get_payment_link(self, link: str) -> dict[str, Any]:
        self._auth()
        return self.world.links[link]


class World:
    """Estado compartido del pey falso, el reloj y los avisos a la tienda."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.transactions: dict[str, dict[str, Any]] = {}
        self.qrs: dict[str, list[dict[str, Any]]] = {}
        self.links: dict[str, dict[str, Any]] = {}
        self.notifications: list[tuple[str, dict[str, Any]]] = []
        self.store_answers = True
        self.fail_next: PeyError | None = None
        self.now = NOW
        self.repo = MemoryRepo()
        self.service = CodiService(
            repo=self.repo, vault=PlainVault(), pey_factory=lambda key: FakePey(key, self),
            notifier=self._notify, clock=lambda: self.now, log=lambda _msg: None,
        )

    def _notify(self, url: str, payload: dict[str, Any]) -> bool:
        self.notifications.append((url, payload))
        return self.store_answers

    def pay_push(self, tx: str, amount: float | None = None) -> None:
        t = self.transactions[tx]
        t.update(status="PAID", datePaid=int(self.now), metadata={"trackingKey": "CK123"})
        if amount is not None:
            t["amount"] = amount

    def pay_qr(self, qr: str, amount: float) -> None:
        self.qrs[qr].append({"id": "tx_qr", "status": "PAID", "amount": amount, "datePaid": int(self.now)})

    def register(self) -> tuple[Any, str]:
        return self.service.register_store(GOOD_KEY, "Tienda Demo", "https://tienda.test/wp-json/pey-codi/v1/notify")
