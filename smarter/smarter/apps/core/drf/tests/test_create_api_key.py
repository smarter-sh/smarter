"""Test the create_api_key management command."""

import re

from django.core.management.base import CommandError

from smarter.apps.core.account.management.tests.base import CommandTestBase
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.utils import to_snake_case


class TestCreateApiKey(CommandTestBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(SmarterAuthToken.objects.filter(user_profile__account=self.account).delete)

    def test_by_username(self):
        output = self.run_command("create_api_key", username=self.admin_user.username, description="d")
        self.assertIn("API key:", output)
        self.assertTrue(
            # API key names are stored in snake_case.
            SmarterAuthToken.objects.filter(
                name=to_snake_case(f"{self.account.account_number}.{self.admin_user.username}")
            ).exists()
        )

    def test_by_account_number(self):
        output = self.run_command("create_api_key", account_number=self.account.account_number)
        self.assertIn("API key:", output)

    def test_by_account_number_and_username(self):
        output = self.run_command(
            "create_api_key", account_number=self.account.account_number, username=self.admin_user.username
        )
        self.assertIn("API key:", output)

    def test_errors(self):
        """Test that missing options, an unknown account, and an unknown user are refused with a message."""
        for options, message in (
            ({}, "Provide an --account_number, a --username, or both."),
            ({"account_number": "0000-0000-0000"}, "There is no account with the account number 0000-0000-0000."),
            ({"username": "no_such_user"}, "There is no user with the username no_such_user."),
            (
                {"account_number": self.account.account_number, "username": self.non_admin_user.username + "x"},
                "There is no user with the username",
            ),
        ):
            with self.subTest(options=options):
                with self.assertRaisesRegex(CommandError, re.escape(message)):
                    self.run_command("create_api_key", **options)

    def test_second_key_gets_a_new_name(self):
        """A second key for the same user gets a suffix, never the name of the first (#971)."""
        self.run_command("create_api_key", username=self.admin_user.username)
        self.run_command("create_api_key", username=self.admin_user.username)
        self.run_command("create_api_key", username=self.admin_user.username)
        base_name = to_snake_case(f"{self.account.account_number}.{self.admin_user.username}")
        names = SmarterAuthToken.objects.filter(user=self.admin_user).values_list("name", flat=True)
        self.assertEqual(sorted(names), sorted([base_name, f"{base_name}_2", f"{base_name}_3"]))

    def test_name(self):
        """--name names the key, and is refused when the user already has a key with that name."""
        self.run_command("create_api_key", username=self.admin_user.username, name="ci_key")
        self.assertTrue(SmarterAuthToken.objects.filter(user=self.admin_user, name="ci_key").exists())
        with self.assertRaisesRegex(CommandError, "already has an API key named ci_key"):
            self.run_command("create_api_key", username=self.admin_user.username, name="ci_key")
