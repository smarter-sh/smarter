"""
The check that keeps a Proxy from reaching Smarter's internal network.

A Proxy's base URL may not be a private, loopback or link-local address, so that a Proxy (or a Provider) cannot be used
to reach the internal network, e.g. a cloud metadata service. Only Proxies that a superuser owns pass
:func:`check_upstream_host`, and even theirs reach a private address only when it is an LLMHost's: the tool worker,
which calls every other custom host, reaches public addresses only.
"""

import ipaddress
import socket

from smarter.apps.backoffice.proxy.exceptions import (
    ProxyConfigurationError,
    ProxyUpstreamError,
)
from smarter.apps.backoffice.proxy.models import Proxy


def host_addresses(host: str) -> list[str]:
    """
    Return the IP addresses of a host name.

    Tests patch it, so that they do not depend on DNS.

    :param host: The host name.
    :returns: The addresses, sorted.
    :raises socket.gaierror: If the name cannot be resolved.
    """
    # sockaddr[0] is the address for AF_INET and AF_INET6, which are the only families that a host name resolves to.
    return sorted({str(info[4][0]) for info in socket.getaddrinfo(host, None)})


def is_public_address(address: str) -> bool:
    """
    Return whether an IP address is on the public internet: not private, loopback, link-local, or reserved.

    :param address: The IP address.
    :returns: True if it is.
    """
    ip = ipaddress.ip_address(address.split("%")[0])
    return ip.is_global and not ip.is_multicast


def check_upstream_host(proxy: Proxy) -> None:
    """
    Refuse a base URL whose host is not on the public internet, unless a superuser owns the Proxy.

    :param proxy: The Proxy.
    :raises ProxyConfigurationError: If the Proxy has no base URL, or its host is not public.
    :raises ProxyUpstreamError: If the host cannot be resolved.
    """
    host = proxy.upstream_host
    if not host:
        raise ProxyConfigurationError(f"Proxy {proxy.name} has no base URL, and neither does its provider.")
    if proxy.user_profile.user.is_superuser:
        return
    try:
        addresses = host_addresses(host)
    except (socket.gaierror, UnicodeError) as e:
        raise ProxyUpstreamError(f"Proxy {proxy.name}: the provider's host {host} cannot be resolved: {e}") from e
    if not addresses or not all(is_public_address(address) for address in addresses):
        raise ProxyConfigurationError(
            f"Proxy {proxy.name}: the provider's host {host} is not on the public internet. "
            "Only a superuser's proxies may forward to private addresses."
        )


__all__ = ["check_upstream_host", "host_addresses", "is_public_address"]
