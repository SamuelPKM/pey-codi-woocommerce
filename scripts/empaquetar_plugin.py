"""Arma dist/pey-codi-woocommerce.zip, listo para subir en WordPress → Plugins → Añadir nuevo."""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "plugin" / "pey-codi-woocommerce"
OUT = ROOT / "dist" / "pey-codi-woocommerce.zip"

OUT.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for path in sorted(SRC.rglob("*")):
        if path.is_file():
            zf.write(path, Path("pey-codi-woocommerce") / path.relative_to(SRC))
print(f"{OUT} ({OUT.stat().st_size // 1024} KB)")
