"""Cifrado de los secretos de cada tienda (API key y secreto del webhook de pey).

En AWS se cifran con una llave de KMS propia del stack: en DynamoDB solo queda
el texto cifrado, y solo las Lambdas de este stack pueden descifrarlo. El
contexto de cifrado ata cada secreto a su tienda: no se puede copiar el valor
cifrado de una tienda a otra.
"""

from __future__ import annotations

import base64
from typing import Any, Protocol


class Vault(Protocol):
    def seal(self, plaintext: str, store_id: str) -> str: ...
    def open(self, sealed: str, store_id: str) -> str: ...


class KmsVault:
    def __init__(self, kms: Any, key_id: str):
        self.kms = kms
        self.key_id = key_id

    def seal(self, plaintext: str, store_id: str) -> str:
        blob = self.kms.encrypt(KeyId=self.key_id, Plaintext=plaintext.encode(),
                                EncryptionContext={"store": store_id})["CiphertextBlob"]
        return base64.b64encode(blob).decode()

    def open(self, sealed: str, store_id: str) -> str:
        result = self.kms.decrypt(CiphertextBlob=base64.b64decode(sealed), KeyId=self.key_id,
                                  EncryptionContext={"store": store_id})
        return result["Plaintext"].decode()


class PlainVault:
    """Sin cifrado real: solo para pruebas."""

    def seal(self, plaintext: str, store_id: str) -> str:
        return f"plain:{store_id}:{plaintext}"

    def open(self, sealed: str, store_id: str) -> str:
        prefix = f"plain:{store_id}:"
        if not sealed.startswith(prefix):
            raise ValueError("el secreto es de otra tienda")
        return sealed[len(prefix):]
