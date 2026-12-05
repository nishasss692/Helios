"""Offline guard: any test that tries to open a network connection fails.

Enforces the Definition of Done: everything works in offline snapshot mode with no live NASA/NOAA
calls and no LLM API key.
"""
import socket

import pytest

_ALLOWED = {"127.0.0.1", "::1", "localhost"}
_orig_connect = socket.socket.connect


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def guard(self, address, *a, **k):
        if getattr(socket, "AF_UNIX", None) is not None and self.family == socket.AF_UNIX:
            return _orig_connect(self, address, *a, **k)
        host = address[0] if isinstance(address, tuple) else address
        if host in _ALLOWED:
            return _orig_connect(self, address, *a, **k)
        raise RuntimeError("Network access is disabled in tests (use data/snapshots fixtures).")

    monkeypatch.setattr(socket.socket, "connect", guard)
