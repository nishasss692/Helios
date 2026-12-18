"""Offline guard: any test that tries to open a network connection fails.

Enforces the Definition of Done: everything works in offline snapshot mode with no live NASA/NOAA
calls and no LLM API key.
"""
import socket

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def guard(*args, **kwargs):
        raise RuntimeError("Network access is disabled in tests (use data/snapshots fixtures).")

    monkeypatch.setattr(socket.socket, "connect", guard)
