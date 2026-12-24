"""I030: mopsov.twse.com.tw only negotiates TLS 1.2 AES256-GCM-SHA384 (RSA key exchange).

Python's default cipher list has no RSA-key-exchange suite, so every MOPS adapter failed with
SSLV3_ALERT_HANDSHAKE_FAILURE. The adapters must use the shared context, which keeps
verification on and only appends the RSA suites after the default (ECDHE) ones.
"""
from __future__ import annotations

import asyncio
import ssl

import httpx
import pytest

import app.mops_financial_analysis as financial_analysis
import app.mops_quarterly_financials as quarterly
import app.sources as sources
from app.mops_tls import MOPS_SSL_CONTEXT, RSA_KEX_FALLBACK


def test_mops_context_offers_rsa_aesgcm_after_ecdhe_and_verifies():
    names = [c["name"] for c in MOPS_SSL_CONTEXT.get_ciphers()]
    assert "AES256-GCM-SHA384" in names
    default_names = [c["name"] for c in ssl.create_default_context().get_ciphers()]
    assert "AES256-GCM-SHA384" not in default_names            # the reason for I030
    first_rsa = min(names.index(c) for c in RSA_KEX_FALLBACK if c in names)
    assert all(names.index(c) < first_rsa for c in names if c.startswith("ECDHE-"))
    assert MOPS_SSL_CONTEXT.verify_mode == ssl.CERT_REQUIRED
    assert MOPS_SSL_CONTEXT.check_hostname


class _Captured(Exception):
    pass


def _capture_verify(monkeypatch):
    seen = []
    real_init = httpx.AsyncClient.__init__

    def fake_init(self, *args, **kwargs):
        seen.append(kwargs.get("verify"))
        real_init(self, *args, **kwargs)

    async def boom(self, *args, **kwargs):
        raise _Captured()

    monkeypatch.setattr(httpx.AsyncClient, "__init__", fake_init)
    monkeypatch.setattr(httpx.AsyncClient, "get", boom)
    monkeypatch.setattr(httpx.AsyncClient, "post", boom)
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    return seen


async def _no_sleep(*_args, **_kwargs):
    return None


def test_mops_revenue_history_page_uses_mops_context(monkeypatch):
    seen = _capture_verify(monkeypatch)
    monkeypatch.setattr(sources, "_mops_revenue_history_cache", {})
    token = sources._request_source_errors.set([])
    try:
        with pytest.raises(sources.UpstreamFetchError):
            asyncio.run(sources._fetch_mops_revenue_page("sii", 115, 9))
    finally:
        sources._request_source_errors.reset(token)
    assert seen and all(v is MOPS_SSL_CONTEXT for v in seen)


def test_mops_quarterly_and_financial_analysis_use_mops_context(monkeypatch):
    seen = _capture_verify(monkeypatch)
    monkeypatch.setattr(quarterly, "_cache_read", lambda *a, **k: None)
    monkeypatch.setattr(financial_analysis, "_cache_read", lambda *a, **k: None)
    token = sources._request_source_errors.set([])
    try:
        try:
            asyncio.run(quarterly._fetch("operating", "sii", 114, 1))
        except Exception:
            pass
        try:
            asyncio.run(financial_analysis._fetch_mops_t51sb02("sii", 113))
        except Exception:
            pass
    finally:
        sources._request_source_errors.reset(token)
    assert len(seen) >= 2 and all(v is MOPS_SSL_CONTEXT for v in seen)
