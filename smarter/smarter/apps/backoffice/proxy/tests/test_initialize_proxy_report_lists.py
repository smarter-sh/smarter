"""Test the initialize_proxy_report_lists management command."""

from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError

from smarter.apps.backoffice.proxy.management.commands import (
    initialize_proxy_report_lists,
)
from smarter.apps.core.account.management.tests.base import CommandTestBase

SEED = "seed_admin_distribution_list"


class TestInitializeProxyReportLists(CommandTestBase):
    """The platform's admin gets the first list, on a new platform only."""

    def test_a_new_platform(self):
        """The list is created for the platform's admin's address."""
        created = MagicMock()
        created.name = "smarter-admin"
        settings = MagicMock(platform_email_admin="admin@example.com")
        with (
            patch.object(initialize_proxy_report_lists, "smarter_settings", settings),
            patch.object(initialize_proxy_report_lists, SEED, return_value=created) as seed,
        ):
            output = self.run_command("initialize_proxy_report_lists")
        seed.assert_called_once_with("admin@example.com")
        self.assertIn("Created the Proxy report distribution list smarter-admin.", output)

    def test_a_platform_with_lists(self):
        with patch.object(initialize_proxy_report_lists, SEED, return_value=None):
            output = self.run_command("initialize_proxy_report_lists")
        self.assertIn("There already are Proxy report distribution lists. None was created.", output)

    def test_an_invalid_address(self):
        """An invalid admin address fails the command, which initialize_platform logs and goes on."""
        with (
            patch.object(initialize_proxy_report_lists, SEED, side_effect=ValidationError("invalid")),
            self.assertRaises(SystemExit),
        ):
            self.run_command("initialize_proxy_report_lists")
