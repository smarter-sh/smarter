"""Test the initialize_account management command, whose sub-commands are patched."""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management.base import CommandError

from smarter.apps.core.account.management.tests.base import CommandTestBase
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.frontoffice.llmclient.const import (
    EXAMPLE_MANIFESTS_REPOSITORY_URL,
    STACKADEMY_REPOSITORY_URL,
)
from smarter.apps.frontoffice.platform_admin.management.commands.initialize_account import (
    EXAMPLE_KINDS_PER_ACCOUNT,
)
from smarter.lib.typing import SmarterDictType, required

MODULE = "smarter.apps.frontoffice.platform_admin.management.commands.initialize_account"


class TestInitializeAccount(CommandTestBase):
    def setUp(self):
        super().setUp()
        patcher = patch(f"{MODULE}.call_command")
        self.call = patcher.start()
        self.addCleanup(patcher.stop)

    def names(self) -> list[str]:
        return [c.args[0] for c in self.call.call_args_list]

    def options(self, **overrides) -> SmarterDictType:
        options = {
            "account_number": self.account.account_number,
            "username": self.non_admin_user.username,
            "email": self.non_admin_user.email,
            "password": "a-password",
            "company_name": self.account.company_name,
        }
        options.update(overrides)
        return {k: v for k, v in options.items() if v is not None}

    def test_existing_user(self):
        """Test that an existing user is updated, and the account's examples are loaded."""
        self.addCleanup(User.objects.filter(pk=self.non_admin_user.pk).update, is_superuser=False, is_staff=False)
        self.run_command("initialize_account", **self.options())
        user = User.objects.get(pk=self.non_admin_user.pk)
        # the administrator of the account only: staff, as the web console expects, but never a superuser.
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertTrue(UserProfile.objects.get(user=user, account=self.account).is_account_admin)
        self.assertEqual(self.names()[0], "create_account")
        # the account's own example plugins and LLMClients, then its own Stackademy project, both deployed.
        loads = [c.kwargs for c in self.call.call_args_list if c.args[0] == "load_from_github"]
        self.assertEqual(
            loads,
            [
                {
                    "url": EXAMPLE_MANIFESTS_REPOSITORY_URL,
                    "account_number": self.account.account_number,
                    "username": self.non_admin_user.username,
                    "include_kind": EXAMPLE_KINDS_PER_ACCOUNT,
                    "skip_missing_references": True,
                    "deploy": True,
                },
                {
                    "url": STACKADEMY_REPOSITORY_URL,
                    "account_number": self.account.account_number,
                    "username": self.non_admin_user.username,
                    "include_kind": EXAMPLE_KINDS_PER_ACCOUNT,
                    "deploy": True,
                },
            ],
        )
        self.assertIn("LLMClient", EXAMPLE_KINDS_PER_ACCOUNT)
        self.assertNotIn("Guardrail", EXAMPLE_KINDS_PER_ACCOUNT)
        self.assertFalse([name for name in self.names() if name.startswith(("add_example_", "deploy_example_"))])
        self.assertNotIn("verify_stackademy", self.names())

    def test_load_failures_are_logged(self):
        """Test that a failure to load either repository doesn't stop the account's initialization."""

        def call(name, **kwargs):
            if name == "load_from_github":
                raise CommandError("no such repository")

        self.call.side_effect = call
        with patch(f"{MODULE}.logger") as logger:
            self.run_command("initialize_account", **self.options())
        self.assertEqual(logger.error.call_count, 2)
        self.assertEqual(self.names().count("load_from_github"), 2)

    def test_new_user(self):
        self.run_command("initialize_account", **self.options(username=self.unique("newuser"), email="bad email"))
        self.assertIn("create_user", self.names())

    def test_invalid_arguments(self):
        """Test that a missing or invalid argument stops the command before any sub-command."""
        for overrides in (
            {"account_number": None},
            {"account_number": "not-an-account"},
            {"username": None},
            {"username": "bad user!"},
            {"password": None},
            {"company_name": None},
        ):
            with self.subTest(overrides=overrides):
                self.call.reset_mock()
                with self.assertRaises(CommandError):
                    self.run_command("initialize_account", **self.options(**overrides))
                self.call.assert_not_called()

    def test_initialize_account_without_password(self):
        from smarter.apps.frontoffice.platform_admin.management.commands.initialize_account import (  # pylint: disable=import-outside-toplevel
            Command,
        )

        command = Command()
        account_number = required(self.account.account_number, "account_number")
        with self.assertRaises(CommandError):
            command.initialize_account(account_number, self.unique("nouser"), "a@example.com", None, "Company")
        self.assertNotIn("load_from_github", self.names())
        command.initialize_account(account_number, self.admin_user.username, "a@example.com", None, "Company")
        self.assertIn("load_from_github", self.names())

    def test_admin_user_failure_fails_the_command(self):
        """An admin user who can't be updated fails the command, and the examples aren't loaded."""
        self.addCleanup(User.objects.filter(pk=self.non_admin_user.pk).update, is_superuser=False, is_staff=False)
        with (
            patch(f"{MODULE}.Command.make_account_admin", side_effect=RuntimeError("database down")),
            patch(f"{MODULE}.Command.handle_completed_success") as success,
            self.assertRaisesRegex(CommandError, "database down"),
        ):
            self.run_command("initialize_account", **self.options())
        success.assert_not_called()
        self.assertNotIn("load_from_github", self.names())

    def test_all(self):
        self.run_command("initialize_account", all=True)
        self.assertIn("create_account", self.names())

    def test_all_continues_after_a_failure(self):
        """With --all, an account that fails, or whose command exits, fails the command after the others have run."""
        for error in (CommandError("no such user"), SystemExit(1)):
            with self.subTest(error=error):
                self.call.reset_mock()
                self.call.side_effect = error
                with self.assertRaises(CommandError):
                    self.run_command("initialize_account", all=True)
                self.assertEqual(self.names().count("create_account"), Account.objects.count())
