from __future__ import annotations

import ssl
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.poolmanager import PoolManager


class LegacyTLSAdapter(HTTPAdapter):
    """HTTP adapter for a few legacy official sites with strict/old TLS stacks.

    Some government websites fail with SSLV3_ALERT_HANDSHAKE_FAILURE under
    modern OpenSSL defaults. Lowering the OpenSSL security level often fixes
    the handshake while still keeping certificate verification enabled.
    """

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any) -> None:
        ctx = ssl.create_default_context()
        try:
            ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
        except Exception:
            pass
        pool_kwargs["ssl_context"] = ctx
        return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)


def build_session(source_cfg: dict[str, Any]) -> requests.Session:
    request_cfg = source_cfg.get("request", {}) or {}
    session = requests.Session()
    if request_cfg.get("ssl_legacy"):
        adapter = LegacyTLSAdapter()
        session.mount("https://", adapter)
    return session


def request_headers(source_cfg: dict[str, Any], default_headers: dict[str, str] | None = None) -> dict[str, str]:
    request_cfg = source_cfg.get("request", {}) or {}
    headers: dict[str, str] = {}
    if default_headers:
        headers.update(default_headers)
    headers.update(source_cfg.get("headers") or {})
    headers.update(request_cfg.get("headers") or {})
    return headers


def request_timeout(source_cfg: dict[str, Any], default: int = 15) -> int:
    request_cfg = source_cfg.get("request", {}) or {}
    return int(source_cfg.get("timeout") or request_cfg.get("timeout_seconds") or default)


def request_verify(source_cfg: dict[str, Any]) -> bool:
    request_cfg = source_cfg.get("request", {}) or {}
    return bool(request_cfg.get("verify", source_cfg.get("verify", True)))
