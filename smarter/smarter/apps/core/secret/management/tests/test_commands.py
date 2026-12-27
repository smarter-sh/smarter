"""
Test the secret app's get_secret and update_secret management commands.

The tests call the commands by name, as ``manage.py`` does, so they also prove that no other app
defines a command with the same name, which would shadow them.
"""

from io import StringIO
from typing import Optional
from unittest.mock import patch

from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.utils.crypto import get_random_string

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.management.commands import get_secret, update_secret
from smarter.apps.core.secret.models import Secret


class TestSecretCommands(TestAccountMixin):
    """
    Test that ``get_secret`` prints a Secret's value and that ``update_secret`` changes it.

    Both commands identify the Secret by its name and owner. The error cases are missing arguments, an unknown Secret, a
    missing user profile, and a value that can't be decrypted or saved. Each test runs a command against a real Secret
    of the account's admin; only the failures and the password prompt are patched.
    """

    def setUp(self):
        super().setUp()
        self.name = f"test_secret_{get_random_string(8).lower()}"
        self.secret = Secret.objects.create(
            user_profile=self.user_profile, name=self.name, description="d", encrypted_value=Secret.encrypt("first")
        )
        self.addCleanup(Secret.objects.filter(pk=self.secret.pk).delete)

    def run_command(self, module, **options) -> str:
        """Run the command that the module defines, by name, and return its output."""
        out = StringIO()
        call_command(module.__name__.rsplit(".", 1)[1], stdout=out, stderr=out, **options)
        return out.getvalue()

    def assert_fails(self, message: str, module, **options) -> None:
        """Assert that a command raises CommandError, with which ``manage.py`` exits with status 1."""
        with self.assertRaisesRegex(CommandError, message):
            self.run_command(module, **options)

    def get_value(self) -> Optional[str]:
        self.secret.refresh_from_db()
        return self.secret.get_secret(update_last_accessed=False)

    def test_commands_belong_to_the_secret_app(self):
        """``manage.py`` runs the secret app's commands: no other app shadows them."""
        commands = get_commands()
        for name in ("get_secret", "update_secret"):
            with self.subTest(command=name):
                self.assertEqual(commands[name], "smarter.apps.core.secret")

    def test_get_secret(self):
        output = self.run_command(get_secret, name=self.name, username=self.admin_user.username)
        self.assertIn("first", output)

    def test_get_secret_missing_arguments(self):
        self.assert_fails("You must provide a name", get_secret)
        self.assert_fails("No username provided", get_secret, name=self.name)

    def test_get_secret_not_found(self):
        self.assert_fails("does not exist", get_secret, name=self.name, username="not_a_user")
        self.assert_fails("does not exist", get_secret, name="not_a_secret", username=self.admin_user.username)

    def test_get_secret_missing_user_profile(self):
        with patch.object(get_secret.UserProfile, "get_cached_object", return_value=None):
            self.assert_fails("does not exist", get_secret, name=self.name, username=self.admin_user.username)

    def test_get_secret_decryption_error(self):
        with patch.object(Secret, "get_secret", side_effect=ValueError("bad key")):
            self.assert_fails("bad key", get_secret, name=self.name, username=self.admin_user.username)

    def test_update_secret(self):
        self.run_command(update_secret, name=self.name, username=self.admin_user.username, value="second")
        self.assertEqual(self.get_value(), "second")

    def test_update_secret_prompts_for_value(self):
        with patch.object(update_secret.getpass, "getpass", return_value="prompted"):
            self.run_command(update_secret, name=self.name, username=self.admin_user.username)
        self.assertEqual(self.get_value(), "prompted")

    def test_update_secret_missing_arguments(self):
        self.assert_fails("You must provide a name", update_secret, value="x")
        self.assert_fails("No username provided", update_secret, name=self.name, value="x")
        self.assertEqual(self.get_value(), "first")

    def test_update_secret_not_found(self):
        with self.assertRaises(SystemExit):
            self.run_command(update_secret, name=self.name, username="not_a_user", value="x")
        with self.assertRaises(SystemExit):
            self.run_command(update_secret, name="not_a_secret", username=self.admin_user.username, value="x")
        self.assertEqual(self.get_value(), "first")

    def test_update_secret_missing_user_profile(self):
        with patch.object(update_secret.UserProfile, "get_cached_object", return_value=None):
            self.assert_fails(
                "does not exist", update_secret, name=self.name, username=self.admin_user.username, value="x"
            )
        self.assertEqual(self.get_value(), "first")

    def test_update_secret_save_error(self):
        with patch.object(Secret, "save", side_effect=RuntimeError("db down")):
            with self.assertRaises(SystemExit):
                self.run_command(update_secret, name=self.name, username=self.admin_user.username, value="x")
        self.assertEqual(self.get_value(), "first")
