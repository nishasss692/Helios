import socket

import pytest


def test_network_is_blocked():
    s = socket.socket()
    with pytest.raises(RuntimeError):
        s.connect(("example.com", 80))
    s.close()
