"""Test the get_accounts management command."""

from unittest.mock import patch

from django.core.management.base import CommandError

from .base import CommandTestBase


class TestGetAccounts(CommandTestBase):
    """
    Test that the command prints the accounts, all of them or those that match a regular expression.

    An invalid regular expression is an error. The command prints a list of dicts, so the test patches ``print()`` to
    read it.
    """

    def test_all_and_filtered(self):
        with patch("builtins.print") as mock_print:
            self.run_command("get_accounts")
            self.run_command("get_accounts", self.account.name)
        filtered = mock_print.call_args_list[-1].args[0]
        self.assertEqual(
            [
                account["accountNumber"] if "accountNumber" in account else account["account_number"]
                for account in filtered
            ],
            [self.account.account_number],
        )

    def test_invalid_regex(self):
        with self.assertRaisesRegex(CommandError, r"\[unclosed is not a valid regular expression"):
            self.run_command("get_accounts", "[unclosed")
