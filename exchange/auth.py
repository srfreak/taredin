"""
Ed25519 asymmetric request signing (Binance-mandated for production keys).
The private key never leaves this server; Binance verifies with the public key.
Signing cost ~0.03ms vs ~3.4ms for RSA-4096 — relevant for the hot path.
"""
import base64
import time
from urllib.parse import urlencode

from cryptography.hazmat.primitives.serialization import load_pem_private_key


class Ed25519Signer:
    def __init__(self, key_path: str):
        with open(key_path, "rb") as f:
            self._key = load_pem_private_key(f.read(), password=None)

    def sign_params(self, params: dict) -> dict:
        """Append timestamp + signature to a request parameter dict."""
        params = dict(params)
        params["timestamp"] = int(time.time() * 1000)
        payload = urlencode(params)
        signature = self._key.sign(payload.encode("ascii"))
        params["signature"] = base64.b64encode(signature).decode("ascii")
        return params
