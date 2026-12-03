"""Tests that the suite cannot reach the network but can still reach PostgreSQL."""

import socket
import urllib.request

import pytest
from django.db import connection
from pytest_socket import SocketBlockedError

# pytest-socket warns as well as raising; these tests expect the block.
pytestmark = pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")


def test_opening_an_internet_socket_is_blocked() -> None:
    """Creating a TCP socket raises ``SocketBlockedError``."""
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_http_requests_are_blocked() -> None:
    """An HTTP request fails before anything leaves the machine."""
    with pytest.raises(SocketBlockedError):
        urllib.request.urlopen("https://api.collegefootballdata.com/")  # nosec B310  # never sent; proves blocking


def test_dns_lookups_are_blocked() -> None:
    """Host name resolution is blocked too."""
    with pytest.raises(SocketBlockedError):
        socket.getaddrinfo("api.collegefootballdata.com", 443)


def test_unix_sockets_are_allowed() -> None:
    """Unix domain sockets still work, for local tools that need them."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as unix_socket:
        assert unix_socket.family == socket.AF_UNIX


@pytest.mark.django_db(transaction=True)
def test_postgresql_reconnects_while_network_is_blocked() -> None:
    """A fresh database connection opens even with sockets blocked."""
    connection.close()
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        assert cursor.fetchone() == (1,)
