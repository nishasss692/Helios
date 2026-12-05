import socket

import pytest


def test_network_is_blocked():
    s = socket.socket()
    with pytest.raises(RuntimeError):
        s.connect(("example.com", 80))
    s.close()


def test_loopback_is_allowed():
    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        _, port = srv.getsockname()
        with socket.socket() as cli:
            cli.connect(("127.0.0.1", port))
