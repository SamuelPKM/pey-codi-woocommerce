"""Cada minuto (EventBridge): revisa con pey los cobros pendientes y reintenta avisos.

Es la red de seguridad: si el webhook de pey nunca llega (o la tienda no lo
configuró), el pedido igual se marca pagado en un par de minutos.
"""

from __future__ import annotations

import json
from typing import Any

from codi.runtime import service


def handler(_event: dict[str, Any], _context: Any = None) -> dict[str, int]:
    counts = service().sweep()
    print(json.dumps({"sweep": counts}))
    return counts
