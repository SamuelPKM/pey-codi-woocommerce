"""Arma .build/lambda: el código de lambdas/ más sus dependencias para Lambda (arm64, Python 3.12).

CDK lo corre solo antes de cada synth/deploy (ver "build" en cdk.json), así no hace falta Docker.
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "lambdas"
OUT = ROOT / ".build" / "lambda"

if OUT.exists():
    shutil.rmtree(OUT)
shutil.copytree(SRC, OUT, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "requirements.txt"))
subprocess.run(
    [sys.executable, "-m", "pip", "install", "--quiet", "-r", str(SRC / "requirements.txt"), "-t", str(OUT),
     "--platform", "manylinux2014_aarch64", "--implementation", "cp", "--python-version", "3.12",
     "--only-binary=:all:", "--upgrade"],
    check=True,
)
print(f"Lambdas listas en {OUT}")
