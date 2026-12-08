"""Imagen del QR CoDi en SVG. El texto de pey se codifica tal cual, sin tocarlo."""

from __future__ import annotations

import base64
import io


def svg_data_uri(qr_string: str) -> str | None:
    try:
        import segno
    except ImportError:  # sin la dependencia, el plugin muestra el texto del QR
        return None
    out = io.BytesIO()
    segno.make(qr_string, error="m", micro=False).save(out, kind="svg", scale=6, border=2,
                                                        xmldecl=False, svgns=True)
    return "data:image/svg+xml;base64," + base64.b64encode(out.getvalue()).decode()
