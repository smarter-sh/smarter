"""
Compare IP addresses with networks, for access restrictions and rate limits.

An operator can restrict an api key, or the MCPServer's operations endpoint, to certain networks. They are written in
CIDR notation, e.g. ``203.0.113.0/24`` for the 256 addresses that begin with ``203.0.113``. The functions have these
purposes:

- :func:`normalized_networks` validates the networks that an operator enters.
- :func:`address_in_networks` decides whether an address is permitted.
- :func:`network_of` determines the network of a client, whose addresses are likely to belong to the same user or
  organization.

See :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks` of an api key, and the setting
:attr:`~smarter.common.conf.settings.Settings.app_mcpserver_operations_allowed_cidrs`.
"""

import ipaddress
from collections.abc import Iterable
from typing import Optional

IPV4_NETWORK_PREFIX = 24
"""The size of the IPv4 networks that :func:`network_of` returns: /24, which has 256 addresses."""

IPV6_NETWORK_PREFIX = 64
"""
The size of the IPv6 networks that :func:`network_of` returns: /64, the size of a single subnet.

A provider usually assigns at least a /64 to each customer, whose devices choose their own addresses within it.
"""


def network_of(address: str) -> Optional[str]:
    """
    Return the network that an address belongs to: a /24 for IPv4, or a /64 for IPv6.

    A server that supports both protocols can represent an IPv4 address as an IPv6 one, e.g. ``::ffff:203.0.113.7``.
    Such an address is treated as the IPv4 address that it contains.

    .. code-block:: python

        network_of("203.0.113.7")    # "203.0.113.0/24"
        network_of("2001:db8::1:2")  # "2001:db8::/64"

    :param address: The address.
    :returns: The network, or None if the address is malformed.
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
    Validate networks, and convert them to their canonical form.

    .. code-block:: python

        normalized_networks(["203.0.113.7/24", "203.0.113.0/24", "198.51.100.4"])
        # ["203.0.113.0/24", "198.51.100.4/32"]

    An address within a network, such as ``203.0.113.7/24``, is replaced by the network itself. A single address becomes
    a network that contains only this address. Duplicates are removed.

    :param values: The networks or addresses, as strings.
    :returns: The networks, in their original order.
    :raises ValueError: If a value isn't a string, or is neither a network nor an address. The message is suitable for
        users.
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
    Return whether an address belongs to at least one of several networks.

    An unknown or malformed address belongs to none, so a request whose address can't be determined is denied. An IPv4
    address in IPv6 notation, e.g. ``::ffff:203.0.113.7``, is treated as the IPv4 address that it contains.

    :param address: The address, or None if it is unknown.
    :param networks: The networks, in CIDR notation. No address belongs to an empty list.
    :returns: True if one of the networks contains the address.
    :raises ValueError: If one of the networks is malformed. See :func:`normalized_networks`.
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
