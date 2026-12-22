"""Test an attestation's signature: :mod:`smarter.apps.frontoffice.interview.modes.attestations`."""

from smarter.apps.frontoffice.interview.modes import (
    attest_error,
)
from smarter.apps.frontoffice.interview.modes.tests.helpers import ModesTestBase


class TestAttestations(ModesTestBase):
    """Test the name that signs an attestation."""

    def test_a_signature(self):
        """Test that an attestation is signed with a full name."""
        self.assertEqual(attest_error("Ada Lovelace"), "")
        self.assertIn("full name", attest_error(" A "))
