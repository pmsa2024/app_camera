from __future__ import annotations

import base64
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from py_vapid.main import b64urlencode


def generate_keys() -> tuple[str, str]:
    vapid = Vapid()
    vapid.generate_keys()

    raw_priv = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    priv_b64 = b64urlencode(raw_priv)

    raw_pub = vapid.public_key.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    pub_b64 = b64urlencode(raw_pub)

    return priv_b64, pub_b64


if __name__ == "__main__":
    priv, pub = generate_keys()
    print("=" * 60)
    print("CAMERA DIY V2 - VAPID Key Pair Generator")
    print("=" * 60)
    print(f"VAPID_PUBLIC_KEY={pub}")
    print(f"VAPID_PRIVATE_KEY={priv}")
    print(f"VAPID_SUBJECT=mailto:admin@example.com")
    print("=" * 60)
