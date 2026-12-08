"""Acceso a DynamoDB (una sola tabla) y una versión en memoria para las pruebas.

Llaves (pk, sk="META"):
  STORE#<id>            la tienda
  CHARGE#<id>           un cobro; gsi "ref" por la referencia de pey,
                        gsi "sweep" (disperso) mientras haya algo que revisar
  IDEM#<tienda>#<llave> llave de idempotencia de un cobro (con TTL)
  HOOK#<tienda>#<id>    webhook-id ya procesado (con TTL)
"""

from __future__ import annotations

import time
from typing import Any, Protocol

from .models import PENDING, Charge, Store

IDEMPOTENCY_TTL = 7 * 24 * 3600
WEBHOOK_TTL = 30 * 24 * 3600


class Conflict(Exception):
    """La escritura condicional no se cumplió (otro ya lo cambió)."""


class Repo(Protocol):
    def put_store(self, store: Store) -> None: ...
    def get_store(self, store_id: str) -> Store | None: ...
    def save_store(self, store: Store) -> None: ...
    def put_charge(self, charge: Charge) -> None: ...
    def get_charge(self, charge_id: str) -> Charge | None: ...
    def save_charge(self, charge: Charge, expected_status: str | None = None) -> None: ...
    def find_by_ref(self, ref: str) -> Charge | None: ...
    def claim_idempotency(self, store_id: str, key: str, charge_id: str) -> str | None: ...
    def release_idempotency(self, store_id: str, key: str) -> None: ...
    def webhook_seen(self, store_id: str, webhook_id: str) -> bool: ...
    def remember_webhook(self, store_id: str, webhook_id: str) -> None: ...
    def list_sweep(self, limit: int) -> list[Charge]: ...
    def list_by_store(self, store_id: str, limit: int) -> list[Charge]: ...


def _store_key(store_id: str) -> dict[str, str]:
    return {"pk": f"STORE#{store_id}", "sk": "META"}


def _charge_key(charge_id: str) -> dict[str, str]:
    return {"pk": f"CHARGE#{charge_id}", "sk": "META"}


class DynamoRepo:
    def __init__(self, table: Any):
        self.table = table
        from botocore.exceptions import ClientError  # disponible en el runtime de Lambda
        self._client_error = ClientError

    def _conditional(self, fn, **kwargs) -> None:
        try:
            fn(**kwargs)
        except self._client_error as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict() from error
            raise

    # Tiendas
    def put_store(self, store: Store) -> None:
        self._conditional(self.table.put_item, Item={**_store_key(store.store_id), **store.to_item()},
                          ConditionExpression="attribute_not_exists(pk)")

    def get_store(self, store_id: str) -> Store | None:
        item = self.table.get_item(Key=_store_key(store_id)).get("Item")
        return Store.from_item(item) if item else None

    def save_store(self, store: Store) -> None:
        self.table.put_item(Item={**_store_key(store.store_id), **store.to_item()})

    # Cobros
    def put_charge(self, charge: Charge) -> None:
        self._conditional(self.table.put_item, Item=self._charge_item(charge),
                          ConditionExpression="attribute_not_exists(pk)")

    def get_charge(self, charge_id: str) -> Charge | None:
        item = self.table.get_item(Key=_charge_key(charge_id), ConsistentRead=True).get("Item")
        return Charge.from_item(item) if item else None

    def save_charge(self, charge: Charge, expected_status: str | None = None) -> None:
        kwargs: dict[str, Any] = {"Item": self._charge_item(charge)}
        if expected_status:
            kwargs["ConditionExpression"] = "#s = :expected"
            kwargs["ExpressionAttributeNames"] = {"#s": "status"}
            kwargs["ExpressionAttributeValues"] = {":expected": expected_status}
        self._conditional(self.table.put_item, **kwargs)

    def find_by_ref(self, ref: str) -> Charge | None:
        from boto3.dynamodb.conditions import Key
        items = self.table.query(IndexName="ref", KeyConditionExpression=Key("pey_ref").eq(ref),
                                 Limit=1).get("Items", [])
        return self.get_charge(items[0]["charge_id"]) if items else None

    def list_sweep(self, limit: int) -> list[Charge]:
        from boto3.dynamodb.conditions import Key
        items = self.table.query(IndexName="sweep", KeyConditionExpression=Key("sweep").eq("1"),
                                 Limit=limit).get("Items", [])
        return [Charge.from_item(i) for i in items]

    def list_by_store(self, store_id: str, limit: int) -> list[Charge]:
        from boto3.dynamodb.conditions import Key
        items = self.table.query(IndexName="store", KeyConditionExpression=Key("store_id").eq(store_id),
                                 ScanIndexForward=False, Limit=limit).get("Items", [])
        return [Charge.from_item(i) for i in items]

    @staticmethod
    def _charge_item(charge: Charge) -> dict[str, Any]:
        return {**_charge_key(charge.charge_id), **charge.to_item()}

    # Idempotencia y webhooks
    def claim_idempotency(self, store_id: str, key: str, charge_id: str) -> str | None:
        pk = {"pk": f"IDEM#{store_id}#{key}", "sk": "META"}
        try:
            self._conditional(self.table.put_item,
                              Item={**pk, "charge_id": charge_id, "ttl": int(time.time()) + IDEMPOTENCY_TTL},
                              ConditionExpression="attribute_not_exists(pk)")
            return None
        except Conflict:
            item = self.table.get_item(Key=pk, ConsistentRead=True).get("Item") or {}
            return item.get("charge_id")

    def release_idempotency(self, store_id: str, key: str) -> None:
        self.table.delete_item(Key={"pk": f"IDEM#{store_id}#{key}", "sk": "META"})

    def webhook_seen(self, store_id: str, webhook_id: str) -> bool:
        key = {"pk": f"HOOK#{store_id}#{webhook_id}", "sk": "META"}
        return "Item" in self.table.get_item(Key=key)

    def remember_webhook(self, store_id: str, webhook_id: str) -> None:
        self.table.put_item(Item={"pk": f"HOOK#{store_id}#{webhook_id}", "sk": "META",
                                  "ttl": int(time.time()) + WEBHOOK_TTL})


class MemoryRepo:
    """La misma interfaz, en memoria. Solo para pruebas y el modo local."""

    def __init__(self) -> None:
        self.stores: dict[str, dict[str, Any]] = {}
        self.charges: dict[str, dict[str, Any]] = {}
        self.idem: dict[str, str] = {}
        self.hooks: set[str] = set()

    def put_store(self, store: Store) -> None:
        if store.store_id in self.stores:
            raise Conflict()
        self.stores[store.store_id] = store.to_item()

    def get_store(self, store_id: str) -> Store | None:
        item = self.stores.get(store_id)
        return Store.from_item(dict(item)) if item else None

    def save_store(self, store: Store) -> None:
        self.stores[store.store_id] = store.to_item()

    def put_charge(self, charge: Charge) -> None:
        if charge.charge_id in self.charges:
            raise Conflict()
        self.charges[charge.charge_id] = charge.to_item()

    def get_charge(self, charge_id: str) -> Charge | None:
        item = self.charges.get(charge_id)
        return Charge.from_item(dict(item)) if item else None

    def save_charge(self, charge: Charge, expected_status: str | None = None) -> None:
        current = self.charges.get(charge.charge_id)
        if expected_status and (current is None or current["status"] != expected_status):
            raise Conflict()
        self.charges[charge.charge_id] = charge.to_item()

    def find_by_ref(self, ref: str) -> Charge | None:
        for item in self.charges.values():
            if item.get("pey_ref") == ref:
                return Charge.from_item(dict(item))
        return None

    def list_sweep(self, limit: int) -> list[Charge]:
        found = [Charge.from_item(dict(i)) for i in self.charges.values() if i.get("sweep") == "1"]
        found.sort(key=lambda c: (c.status != PENDING, c.created_at))
        return found[:limit]

    def list_by_store(self, store_id: str, limit: int) -> list[Charge]:
        found = [Charge.from_item(dict(i)) for i in self.charges.values() if i["store_id"] == store_id]
        found.sort(key=lambda c: c.created_at, reverse=True)
        return found[:limit]

    def claim_idempotency(self, store_id: str, key: str, charge_id: str) -> str | None:
        k = f"{store_id}#{key}"
        if k in self.idem:
            return self.idem[k]
        self.idem[k] = charge_id
        return None

    def release_idempotency(self, store_id: str, key: str) -> None:
        self.idem.pop(f"{store_id}#{key}", None)

    def webhook_seen(self, store_id: str, webhook_id: str) -> bool:
        return f"{store_id}#{webhook_id}" in self.hooks

    def remember_webhook(self, store_id: str, webhook_id: str) -> None:
        self.hooks.add(f"{store_id}#{webhook_id}")
