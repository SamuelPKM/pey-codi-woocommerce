"""POST /webhooks/pey/{storeId}: avisos de pago de pey, uno por tienda (cada una tiene su API key)."""

from __future__ import annotations

import re
from typing import Any, Callable

from codi.runtime import headers_of, json_response, raw_body, service
from codi.service import CodiService

_PATH = re.compile(r"^/webhooks/pey/([a-f0-9]{16})$")


def make_handler(get_service: Callable[[], CodiService]):
    def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
        match = _PATH.match(event.get("rawPath") or "")
        if not match:
            return json_response(404, {"result": "unknown_store"})
        status, result = get_service().handle_webhook(match.group(1), raw_body(event), headers_of(event))
        return json_response(status, {"result": result})
    return handler


handler = make_handler(service)
