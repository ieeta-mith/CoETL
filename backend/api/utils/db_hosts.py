"""Which databases a workflow may connect to.

A workflow names the host of a database, and a worker on the internal network connects to it. Left
unchecked, that is a way to reach anything the worker can reach - the other services in the stack,
the host itself, a cloud provider's metadata address. So a host has to be on a list the operator
keeps, and some addresses are never acceptable whatever the list says.

Never: loopback, link-local (which includes the metadata address), unspecified, multicast and
reserved addresses - checked on every address a name resolves to, so a listed name that resolves to
one is still refused. Otherwise: the host is accepted only if its name is on the list, or every
address it resolves to is inside a listed network. An empty list accepts nothing.

The check is made when the workflow is submitted. A name that resolves differently by the time a
worker connects is not caught, which is why a list of names the operator controls is safer than a
list of networks.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable

_NAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


class HostRefused(ValueError):
    """The host is not one a workflow may connect to."""


Resolver = Callable[[str], list[str]]


def resolve(host: str) -> list[str]:
    """Every address a name resolves to."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise HostRefused("Database host could not be resolved") from exc
    return sorted({info[4][0] for info in infos})


def _unmapped(address: ipaddress._BaseAddress) -> ipaddress._BaseAddress:
    """An IPv4 address written as IPv6 (`::ffff:127.0.0.1`) is judged as the IPv4 address it is."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _never_acceptable(address: ipaddress._BaseAddress) -> bool:
    return (
        address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_multicast
        or address.is_reserved
    )


class DatabaseHostPolicy:
    def __init__(self, entries: tuple[str, ...] = (), *, resolver: Resolver = resolve) -> None:
        self._names: set[str] = set()
        self._networks: list[ipaddress._BaseNetwork] = []
        self._resolver = resolver
        for entry in entries:
            try:
                self._networks.append(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                self._names.add(entry.lower())

    def check(self, host: str) -> None:
        """Return if the workflow may connect to `host`, or raise `HostRefused`."""
        if not isinstance(host, str) or not host.strip():
            raise HostRefused("Database host is required")
        host = host.strip()

        try:
            addresses = [_unmapped(ipaddress.ip_address(host))]
            named = False
        except ValueError:
            if not _NAME.fullmatch(host) or ".." in host:
                raise HostRefused("Database host is not a valid host name or address") from None
            if host.lower() == "localhost" or host.lower().endswith(".localhost"):
                raise HostRefused("Database host is not permitted") from None
            addresses = [_unmapped(ipaddress.ip_address(a)) for a in self._resolver(host.lower())]
            named = True

        if not addresses or any(_never_acceptable(a) for a in addresses):
            raise HostRefused("Database host is not permitted")

        if named and host.lower() in self._names:
            return
        if all(any(a in network for network in self._networks) for a in addresses):
            return
        raise HostRefused("Database host is not permitted")
