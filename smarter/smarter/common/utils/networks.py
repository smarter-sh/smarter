"""
Address allowlists: networks written as CIDR ranges, and whether a client address is in one.

An API key's :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks` and the operations endpoint's
:attr:`~smarter.common.conf.settings.Settings.app_mcpserver_operations_allowed_cidrs` use them (issue #1303).
:func:`network_of` gives the network that a client address belongs to, by which the probe throttle counts (issue #1321).
"""

import ipaddress
from collections.abc import Iterable
from typing import Optional

IPV4_NETWORK_PREFIX = 24
"""The prefix length of the network that :func:`network_of` returns for an IPv4 address."""

IPV6_NETWORK_PREFIX = 64
"""The prefix length of the network that :func:`network_of` returns for an IPv6 address: one subnet."""


def network_of(address: str) -> Optional[str]:
    """
    Return the network that a client's address belongs to: its /24 for IPv4, or its /64 for IPv6.

    An IPv4 client that reaches an IPv6 socket is written ``::ffff:a.b.c.d``, and gets its IPv4 network.

    :param address: The client's address.
    :returns: The network as a CIDR range, e.g. ``203.0.113.0/24``, or None if the address is malformed.
    """
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    prefix = IPV4_NETWORK_PREFIX
    if ip.version == 6:
        prefix = IPV6_NETWORK_PREFIX
    network = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
    return str(network)


def normalized_networks(values: Iterable[object]) -> list[str]:
    """
    Return networks, given as CIDR ranges or single addresses, in their canonical form, without duplicates.

    A range with host bits set, e.g. ``203.0.113.7/24``, is the network that holds it, ``203.0.113.0/24``. A single
    address is its own network, e.g. ``203.0.113.7/32``.

    :param values: The networks, as strings.
    :returns: The networks, in their order, as strings.
    :raises ValueError: If a value isn't a string, or isn't a network or an address.
    """
    retval: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"a network must be a CIDR range, e.g. 203.0.113.0/24, not {value!r}")
        try:
            network = ipaddress.ip_network(value.strip(), strict=False)
        except ValueError as e:
            raise ValueError(f"{value!r} is not a CIDR range, e.g. 203.0.113.0/24 or 2001:db8::/32") from e
        text = str(network)
        if text not in retval:
            retval.append(text)
    return retval


def address_in_networks(address: Optional[str], networks: Iterable[str]) -> bool:
    """
    Return whether an address is in one of some networks.

    An IPv4 client that reaches an IPv6 socket is written ``::ffff:a.b.c.d``, and is matched as its IPv4 address.

    :param address: The client's address, or None if it isn't known.
    :param networks: The networks, as CIDR ranges in the form :func:`normalized_networks` returns.
    :returns: True if the address is in one of them. An unknown or malformed address is in none.
    """
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    for value in networks:
        network = ipaddress.ip_network(value, strict=False)
        if ip.version == network.version and ip in network:
            return True
    return False


__all__ = ["address_in_networks", "network_of", "normalized_networks"]
