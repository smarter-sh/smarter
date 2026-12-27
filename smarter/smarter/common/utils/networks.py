"""
Functions for IP networks in CIDR notation, which address allowlists and rate limits use.

Examples are :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks` of an API key, and the setting
:attr:`~smarter.common.conf.settings.Settings.app_mcpserver_operations_allowed_cidrs`.
"""

import ipaddress
from collections.abc import Iterable
from typing import Optional

IPV4_NETWORK_PREFIX = 24
"""The prefix length of the IPv4 networks that :func:`network_of` returns."""

IPV6_NETWORK_PREFIX = 64
"""The prefix length of the IPv6 networks that :func:`network_of` returns, which is that of one subnet."""


def network_of(address: str) -> Optional[str]:
    """
    Return the network of an address: a /24 for IPv4, or a /64 for IPv6.

    An IPv4-mapped IPv6 address, e.g. ``::ffff:203.0.113.7``, is treated as its IPv4 address.

    :param address: The address.
    :returns: The network, e.g. ``203.0.113.0/24``, or None if the address is malformed.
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
    Return networks in canonical form, without duplicates.

    The host bits of a network are cleared, e.g. ``203.0.113.7/24`` becomes ``203.0.113.0/24``. A single address becomes
    a network of its own, e.g. ``203.0.113.7/32``.

    :param values: The networks or addresses, as strings.
    :returns: The networks, in their original order.
    :raises ValueError: If a value isn't a string, or is neither a network nor an address.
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
    Return whether an address belongs to any of the given networks.

    An IPv4-mapped IPv6 address, e.g. ``::ffff:203.0.113.7``, is treated as its IPv4 address.

    :param address: The address, or None if it is unknown.
    :param networks: The networks, in CIDR notation.
    :returns: True if one of the networks contains the address. False if the address is unknown or malformed.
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
