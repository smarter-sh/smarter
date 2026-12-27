"""
Provide the users, accounts and charges that the tests of the account reports share.

:class:`AccountReportsTestBase` creates users of two accounts, a resource that one of them owns, and the charges of
their LLM calls in the autumn of 2026. The charges are made as in production: each call is charged to the user's
profile, their account and what they used, by :func:`~smarter.apps.core.account.tasks.billing.create_charge`, with the
key of the call's journal entry.
"""

from datetime import datetime
from datetime import timezone as dt_timezone
from decimal import Decimal

from smarter.apps.core.account.models import (
    Account,
    AggregatedCharges,
    Charge,
    ChargeTypes,
    User,
    UserProfile,
)
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.secret.models import Secret

from .factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from .mixins import TestAccountMixin

LAST_LOGIN = datetime(2026, 11, 20, 8, 30, tzinfo=dt_timezone.utc)
"""When the non-admin user last signed in."""

AUTUMN = {"start": "2026-09-01", "end": "2026-11-30"}
"""The range of a user's detail that has every month of the class's calls."""


class AccountReportsTestBase(TestAccountMixin):
    """
    Provide users of two accounts, and their LLM calls in the autumn of 2026 (UTC), to the tests of the reports.

    The test account (A) has four users:

    - its admin, a superuser, whose profile is :attr:`user_profile`;
    - :attr:`staff_user_profile`, who administers the account and owns :attr:`api_key`;
    - :attr:`non_admin_user_profile`, who owns :attr:`secret`;
    - :attr:`inactive_user_profile`, who may not sign in.

    Another account (B) has :attr:`other_user_profile`. Each call is charged to the user and their account, and the
    non-admin's calls also to :attr:`secret`'s record locator:

    1. November 2nd, 12:00: the non-admin; 100 + 50 tokens, $0.15.
    2. November 3rd, 12:00: the non-admin; 200 + 100 tokens, $0.30.
    3. October 15th, 12:00: the non-admin; 1 + 1 tokens, $0.50.
    4. November 9th, 12:00: the other user; 500 + 500 tokens, $1.00.
    5. October 1st, 12:00: the staff user; 10 + 10 tokens, $0.02.

    There are also :class:`AggregatedCharges` of three of the non-admin's calls on September 15th, 600 + 300 tokens and
    $0.90, whose own charges were deleted when they were aggregated.

    The non-admin's lifetime usage is therefore 6 calls, 1,352 tokens and $1.85, the staff user's 1 call, 20 tokens and
    $0.02, and that of account A's users 7 calls, 1,372 tokens and $1.87.
    """

    staff_user: User
    staff_user_profile: UserProfile
    inactive_user: User
    inactive_user_profile: UserProfile
    other_user: User
    other_account: Account
    other_user_profile: UserProfile
    secret: Secret
    api_key: SmarterAuthToken
    journal_keys: list[str]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal_keys = []
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()
        cls.inactive_user, _, cls.inactive_user_profile = mortal_user_factory(account=cls.account)
        cls.inactive_user.is_active = False
        cls.inactive_user.save()
        cls.non_admin_user.last_login = LAST_LOGIN
        cls.non_admin_user.save()
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.secret = Secret.objects.create(
            user_profile=cls.non_admin_user_profile,
            name=f"test_account_reports_{cls.hash_suffix}",
            description="A secret that the non-admin user owns, for unit testing.",
            encrypted_value=Secret.encrypt("not-a-real-secret"),
        )
        cls.api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=cls.staff_user,
            user_profile=cls.staff_user_profile,
            name=f"test_account_reports_{cls.hash_suffix}"[:50],
            description="A Smarter API key that the staff user owns, for unit testing.",
            is_active=True,
        )
        cls.create_calls()

    @classmethod
    def tearDownClass(cls):
        try:
            Charge.objects.filter(journal_key__in=cls.journal_keys).delete()
            AggregatedCharges.objects.filter(resource_locator=cls.non_admin_user_profile.record_locator).delete()
            Secret.objects.filter(pk=cls.secret.pk).delete()
            SmarterAuthToken.objects.filter(pk=cls.api_key.pk).delete()
            factory_account_teardown(
                user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile
            )
            factory_account_teardown(user=cls.inactive_user, account=None, user_profile=cls.inactive_user_profile)
            factory_account_teardown(user=cls.staff_user, account=None, user_profile=cls.staff_user_profile)
        finally:
            super().tearDownClass()

    @classmethod
    def charge(cls, locators: list[str], when: datetime, prompt_tokens: int, completion_tokens: int, cost: str) -> None:
        """
        Charge one call to each of its record locators, with the key of a journal entry, at a time in UTC.

        :param locators: The record locators that the call is charged to.
        :param when: The call's time, naive, in UTC.
        :param prompt_tokens: The call's prompt tokens.
        :param completion_tokens: The call's completion tokens.
        :param cost: The call's cost, in USD.
        """
        journal_key = new_journal_key()
        cls.journal_keys.append(journal_key)
        for resource_locator in locators:
            create_charge(
                resource_locator=resource_locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                total_cost=cost,
                model="gpt-6-luna",
                journal_key=journal_key,
            )
        # created_at is set on create: move it to the time of the call.
        created_at = when.replace(tzinfo=dt_timezone.utc)
        Charge.objects.filter(journal_key=journal_key).update(created_at=created_at)

    @classmethod
    def user_locators(cls, user_profile: UserProfile) -> list[str]:
        """
        Return the record locators that a user's call is charged to: the user's and their account's.

        :param user_profile: The user's profile.
        :returns: The record locators.
        """
        retval = [user_profile.record_locator, user_profile.account.record_locator]
        return retval

    @classmethod
    def create_calls(cls) -> None:
        """Create the charges that the class's docstring lists."""
        non_admin = cls.user_locators(cls.non_admin_user_profile)
        non_admin.append(cls.secret.record_locator)
        cls.charge(non_admin, datetime(2026, 11, 2, 12), 100, 50, "0.15")
        cls.charge(non_admin, datetime(2026, 11, 3, 12), 200, 100, "0.30")
        cls.charge(non_admin, datetime(2026, 10, 15, 12), 1, 1, "0.50")
        cls.charge(cls.user_locators(cls.other_user_profile), datetime(2026, 11, 9, 12), 500, 500, "1.00")
        cls.charge(cls.user_locators(cls.staff_user_profile), datetime(2026, 10, 1, 12), 10, 10, "0.02")
        AggregatedCharges.objects.create(
            resource_locator=cls.non_admin_user_profile.record_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            year=2026,
            month=9,
            day=15,
            hour=12,
            records=3,
            prompt_tokens=600,
            completion_tokens=300,
            total_tokens=900,
            total_cost=Decimal("0.90"),
        )


__all__ = ["AUTUMN", "LAST_LOGIN", "AccountReportsTestBase"]
