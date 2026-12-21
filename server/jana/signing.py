"""Signed answers: the Kindle trusts nothing else.

The signature covers the exact bytes of the payload, not its JSON meaning, so both sides need no
common way to write JSON. The Kindle checks it with
`openssl dgst -sha256 -verify server-pub.pem -signature answer.sig answer.payload`.
"""

import base64
import functools
import json
import pathlib

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import pydantic

from jana import config


@functools.cache
def _key(path: pathlib.Path) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise TypeError(f"{path} is not an elliptic curve key")
    return key


def has_key() -> bool:
    """Whether answers can be signed."""
    try:
        _key(config.settings.keys / "server-key.pem")
    except Exception:
        return False
    return True


def envelope(answer: pydantic.BaseModel) -> bytes:
    """`{"payload": <base64>, "sig": <base64 DER>}` for one answer."""
    payload = answer.model_dump_json(exclude_none=True).encode()
    key = _key(config.settings.keys / "server-key.pem")
    signature = key.sign(payload, ec.ECDSA(hashes.SHA256()))
    return json.dumps(
        {
            "payload": base64.b64encode(payload).decode(),
            "sig": base64.b64encode(signature).decode(),
        }
    ).encode()


def check_release(signed: bytes, signature: str) -> None:
    """Raise `cryptography.exceptions.InvalidSignature` unless the master key signed a file, as
    the Kindle will check it too. Only the giver's laptop has the public half; elsewhere this does
    nothing."""
    file = config.settings.keys / "master-pub.pem"
    if not file.exists():
        return
    key = serialization.load_pem_public_key(file.read_bytes())
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise TypeError(f"{file} is not an elliptic curve key")
    key.verify(base64.b64decode(signature), signed, ec.ECDSA(hashes.SHA256()))
