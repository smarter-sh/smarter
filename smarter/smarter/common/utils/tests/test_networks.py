"""Test :mod:`smarter.common.utils.networks`, the address allowlists of API keys and the operations endpoint."""

from smarter.common.utils.networks import (
    address_in_networks,
    network_of,
    normalized_networks,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestNetworks(SmarterTestBase):
    """Test parsing networks, and matching an address against them."""

    def test_normalized(self):
        """Ranges and addresses are written in their canonical form, once each, in their order."""
        values = [" 203.0.113.7/24", "2001:DB8::/32", "198.51.100.9", "203.0.113.0/24", "::1"]
        self.assertEqual(normalized_networks(values), ["203.0.113.0/24", "2001:db8::/32", "198.51.100.9/32", "::1/128"])
        self.assertEqual(normalized_networks([]), [])

    def test_invalid(self):
        """A value that isn't a range or an address, or isn't a string, is refused."""
        for value in ("not-a-network", "203.0.113.0/33", "", 42):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    normalized_networks([value])

    def test_network_of(self):
        """An IPv4 address belongs to its /24, an IPv6 address to its /64, and a malformed one to none."""
        cases = {
            "8.8.4.4": "8.8.4.0/24",
            "::ffff:8.8.4.4": "8.8.4.0/24",
            "2001:4860:4860:1::8888": "2001:4860:4860:1::/64",
            "garbage": None,
            "": None,
        }
        for address, expected in cases.items():
            with self.subTest(address=address):
                self.assertEqual(network_of(address), expected)

    def test_matching(self):
        """IPv4 and IPv6 addresses match their own family's ranges; an IPv4 address written as IPv6 matches IPv4."""
        networks = ["8.8.4.0/24", "2001:4860::/32"]
        cases = {
            "8.8.4.4": True,
            "::ffff:8.8.4.4": True,
            "2001:4860:4860::8888": True,
            "8.8.8.8": False,
            "2001:db8::1": False,
            None: False,
            "": False,
            "garbage": False,
        }
        for address, expected in cases.items():
            with self.subTest(address=address):
                self.assertEqual(address_in_networks(address, networks), expected)
        self.assertFalse(address_in_networks("8.8.4.4", []))
