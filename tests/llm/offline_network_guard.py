"""Plugin pytest opt-in: chặn network ngoài loopback, không gọi provider thật."""
import ipaddress
import socket
import pytest


@pytest.fixture(autouse=True)
def offline_guard(monkeypatch):
    original, original_ex = socket.socket.connect, socket.socket.connect_ex

    def check(address):
        try:
            allowed = isinstance(address, tuple) and ipaddress.ip_address(address[0]).is_loopback
        except ValueError:
            allowed = False
        if not allowed:
            raise AssertionError("External network disabled for offline Role D verification")

    def connect(self, address):
        check(address)
        return original(self, address)

    def connect_ex(self, address):
        check(address)
        return original_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
