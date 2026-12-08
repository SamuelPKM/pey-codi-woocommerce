"""API para el plugin (API Gateway HTTP API, payload v2).

  POST  /stores              alta de una tienda (sin token): {apiKey, name, callbackUrl}
  GET   /stores/me           datos de la tienda y salud del webhook
  PATCH /stores/me           {webhookSecret?, callbackUrl?, apiKey?, name?}
  POST  /charges             crea un cobro (Idempotency-Key recomendada)
  GET   /charges/{id}        estado del cobro (si está pendiente, pregunta a pey)
  GET   /charges             lista (?status=pending&method=qr&limit=50)
  POST  /stores/me/link      código de solo lectura para otra app (p. ej. Cóbrale)
  DELETE /stores/me/link     lo revoca

Con el código de solo lectura (Bearer lk_...) solo se puede leer: GET /stores/me
(nombre de la tienda) y GET /charges.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from codi.qr import svg_data_uri
from codi.runtime import (headers_of, json_body, json_response, problem_response, public_base_url,
                          service)
from codi.service import ApiProblem, CodiService

_CHARGE_PATH = re.compile(r"^/charges/([a-f0-9]{20})$")


def charge_view(charge) -> dict[str, Any]:
    view = charge.public()
    if view.get("qrString"):
        svg = svg_data_uri(view["qrString"])
        if svg:
            view["qrSvg"] = svg
    return view


def route(svc: CodiService, event: dict[str, Any]) -> dict[str, Any]:
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath") or "/"
    headers = headers_of(event)

    if method == "POST" and path == "/stores":
        body = json_body(event)
        store, token = svc.register_store(str(body.get("apiKey") or ""), str(body.get("name") or ""),
                                          str(body.get("callbackUrl") or ""))
        return json_response(201, {**svc.store_view(store, public_base_url(event)), "token": token})

    if method == "GET" and path in ("/stores/me", "/charges"):
        store, read_only = svc.authenticate_reader(headers.get("authorization"))
        if path == "/charges":
            charges = svc.list_charges(store, event.get("queryStringParameters") or {})
            return json_response(200, {"charges": [charge_view(c) for c in charges]})
        if read_only:
            return json_response(200, {"storeId": store.store_id, "name": store.name})
        return json_response(200, svc.store_view(store, public_base_url(event)))

    store = svc.authenticate(headers.get("authorization"))
    if path == "/stores/me/link" and method == "POST":
        return json_response(201, {"linkToken": svc.create_link(store)})
    if path == "/stores/me/link" and method == "DELETE":
        svc.revoke_link(store)
        return json_response(200, {"linked": False})
    if path == "/stores/me" and method == "PATCH":
        store = svc.update_store(store, json_body(event))
        return json_response(200, svc.store_view(store, public_base_url(event)))
    if path == "/charges" and method == "POST":
        charge, created = svc.create_charge(store, json_body(event), headers.get("idempotency-key"))
        return json_response(201 if created else 200, charge_view(charge))
    match = _CHARGE_PATH.match(path)
    if match and method == "GET":
        return json_response(200, charge_view(svc.get_charge(store, match.group(1))))
    raise ApiProblem(404, "No existe esa ruta", "not_found")


def make_handler(get_service: Callable[[], CodiService]):
    def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
        try:
            return route(get_service(), event)
        except ApiProblem as error:
            return problem_response(error)
    return handler


handler = make_handler(service)
