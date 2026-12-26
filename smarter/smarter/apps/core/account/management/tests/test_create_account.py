"""Test the create_account management command."""

from django.core.management.base import CommandError

from smarter.apps.core.account.membership.new_accounts import account_resource_name
from smarter.apps.core.account.models import Account

from .base import CommandTestBase


class TestCreateAccount(CommandTestBase):
    """
    Test that the command creates an account, or updates the one that has the given account number.

    Only the options that are given change an existing account, and ``--create_only`` refuses to change one at all. An
    invalid value, parent or sharing scope creates nothing. The tests use account numbers that begin with ``9999``, or
    unique company names, and delete what they create.
    """

    def test_create_by_account_number(self):
        """Test that an account is created with an account number, and then updated."""
        account_number = "9999-0000-0001"
        self.addCleanup(Account.objects.filter(account_number=account_number).delete)
        self.run_command("create_account", account_number=account_number, company_name="Test Command Company")
        account = Account.objects.get(account_number=account_number)
        self.assertEqual(account.company_name, "Test Command Company")
        self.assertEqual(account.name, "test_command_company")
        self.run_command("create_account", account_number=account_number, company_name="Renamed Company")
        self.assertEqual(Account.objects.get(account_number=account_number).company_name, "Renamed Company")

    def test_create_by_company_name(self):
        company_name = self.unique("TestCompany")
        self.addCleanup(Account.objects.filter(company_name=company_name).delete)
        self.run_command("create_account", company_name=company_name)
        self.assertTrue(Account.objects.filter(company_name=company_name).exists())
        self.run_command("create_account", company_name=company_name)
        self.assertEqual(Account.objects.filter(company_name=company_name).count(), 1)

    def test_create_only(self):
        """Test that --create_only creates an account, and never changes one that exists."""
        account_number = "9999-0000-0004"
        company_name = f"{self.unique('Test')}, Été (Section 1)"
        self.addCleanup(Account.objects.filter(account_number=account_number).delete)
        options = {"account_number": account_number, "company_name": company_name, "create_only": True}
        self.run_command("create_account", **options)
        account = Account.objects.get(account_number=account_number)
        self.assertRegex(account.name, r"^test_[a-z0-9_]+_ete_section_1$")
        with self.assertRaisesRegex(CommandError, "The account number belongs to another account"):
            self.run_command("create_account", **{**options, "company_name": "Renamed"})
        with self.assertRaisesRegex(CommandError, "The company name belongs to another account"):
            self.run_command("create_account", company_name=company_name.upper(), create_only=True)
        account.refresh_from_db()
        self.assertEqual(account.company_name, company_name)

    def test_details_and_hierarchy(self):
        """Test that every field is saved, that only given options change an account, and that bad ones create none."""
        parent_number = "9999-0000-0005"
        account_number = "9999-0000-0006"
        self.addCleanup(Account.objects.filter(account_number=parent_number).delete)
        self.addCleanup(Account.objects.filter(account_number=account_number).delete)
        self.run_command(
            "create_account", account_number=parent_number, company_name="Parent Company", share_scope="self"
        )
        parent = Account.objects.get(account_number=parent_number)
        self.assertEqual(parent.share_scope, parent)

        options = {"account_number": account_number, "company_name": "Department"}
        for invalid, message in (
            ({"currency": "dollars"}, "currency is not valid"),
            ({"city": "x" * 256}, "city is too long"),
            ({"parent": "9999-0000-9999"}, "--parent: no account has the number"),
            ({"share_scope": parent_number}, "may share its resources only with itself or one of its ancestors"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(CommandError, message):
                self.run_command("create_account", **options, **invalid)
            self.assertFalse(Account.objects.filter(account_number=account_number).exists())

        self.run_command(
            "create_account",
            **options,
            parent=parent_number,
            share_scope=parent_number,
            timezone="America/Denver",
            inactive=True,
            no_shared_resources=True,
            has_students=True,
        )
        self.run_command("create_account", account_number=account_number, city="Denver")
        account = Account.objects.get(account_number=account_number)
        self.assertEqual(account.parent, parent)
        self.assertEqual(account.share_scope, parent)
        self.assertEqual((account.city, account.timezone), ("Denver", "America/Denver"))
        self.assertFalse(account.is_active)
        self.assertFalse(account.use_shared_resources)
        self.assertTrue(parent.use_shared_resources)
        self.assertTrue(account.has_students)
        self.assertFalse(parent.has_students)

    def test_resource_name_without_latin_letters(self):
        self.assertEqual(account_resource_name("東京"), "account")

    def test_neither(self):
        before = Account.objects.count()
        with self.assertRaisesRegex(CommandError, "Provide a --company_name"):
            self.run_command("create_account")
        with self.assertRaisesRegex(CommandError, "Provide a --company_name for the new account 9999-0000-0002"):
            self.run_command("create_account", account_number="9999-0000-0002")
        self.assertEqual(Account.objects.count(), before)

    def test_update_without_company_name_keeps_it(self):
        """Test that an existing account keeps its company name when none is given."""
        account_number = "9999-0000-0003"
        self.addCleanup(Account.objects.filter(account_number=account_number).delete)
        self.run_command("create_account", account_number=account_number, company_name="Kept Company")
        self.run_command("create_account", account_number=account_number)
        self.assertEqual(Account.objects.get(account_number=account_number).company_name, "Kept Company")
