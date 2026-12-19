"""TLS context for mopsov.twse.com.tw (I030).

Since 2026-11-30 the old MOPS host only negotiates TLS 1.2 with
``AES256-GCM-SHA384`` (plain RSA key exchange, no ECDHE). Python 3.10+'s default
cipher list only offers ECDHE/DHE suites, so every request failed with
``SSLV3_ALERT_HANDSHAKE_FAILURE`` while curl still worked.

The context keeps certificate and hostname verification (certifi CA bundle, same
as httpx's default) and Python's default suites in their original order; it only
appends the RSA-key-exchange AES-GCM suites as a last resort, so hosts that offer
ECDHE (mops.twse.com.tw, TWSE, TPEx) still negotiate ECDHE.
"""
from __future__ import annotations

import ssl

import certifi

RSA_KEX_FALLBACK = ("AES256-GCM-SHA384", "AES128-GCM-SHA256")


def make_mops_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    tls12 = [c["name"] for c in ctx.get_ciphers() if c.get("protocol") != "TLSv1.3"]
    ctx.set_ciphers(":".join(tls12 + [c for c in RSA_KEX_FALLBACK if c not in tls12]))
    return ctx


MOPS_SSL_CONTEXT = make_mops_ssl_context()
