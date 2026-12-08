"""Arma el servicio con los recursos reales de AWS (una vez por contenedor de Lambda)."""

from __future__ import annotations

import base64
import json
import os
from functools import lru_cache
from typing import Any

from .pey import PeyClient
from .repo import DynamoRepo
from .service import ApiProblem, CodiService
from .vault import KmsVault


@lru_cache(maxsize=1)
def service() -> CodiService:
    import boto3  # incluido en el runtime de Lambda

    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    vault = KmsVault(boto3.client("kms"), os.environ["KEY_ID"])
    base_url = os.environ.get("PEY_BASE_URL", "https://api.pey.mx")
    return CodiService(
        repo=DynamoRepo(table),
        vault=vault,
        pey_factory=lambda api_key: PeyClient(api_key=api_key, base_url=base_url),
        allow_http_callbacks=os.environ.get("ALLOW_HTTP_CALLBACKS") == "1",
    )


def json_response(status: int, body: Any, headers: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store",
                    **(headers or {})},
        "body": json.dumps(body, ensure_ascii=False),
    }


def problem_response(error: ApiProblem) -> dict[str, Any]:
    return json_response(error.status, {"error": {"code": error.code, "message": str(error)}})


def raw_body(event: dict[str, Any]) -> bytes:
    body = event.get("body") or ""
    return base64.b64decode(body) if event.get("isBase64Encoded") else body.encode("utf-8")


def json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = raw_body(event)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise ApiProblem(400, "El cuerpo debe ser JSON") from error
    if not isinstance(data, dict):
        raise ApiProblem(400, "El cuerpo debe ser un objeto JSON")
    return data


def headers_of(event: dict[str, Any]) -> dict[str, str]:
    return {k.lower(): v for k, v in (event.get("headers") or {}).items()}


def public_base_url(event: dict[str, Any]) -> str:
    """La URL pública de esta API, tal como la llamaron (para armar la URL del webhook)."""
    ctx = event.get("requestContext") or {}
    stage = ctx.get("stage")
    base = f"https://{ctx.get('domainName', 'localhost')}"
    return base if not stage or stage == "$default" else f"{base}/{stage}"
