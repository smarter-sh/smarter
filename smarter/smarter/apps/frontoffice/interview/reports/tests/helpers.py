"""
The fixtures of the Interview reports' tests: an order's runs, in the LLMClients of two users of one account.

:class:`InterviewReportsTestBase` builds them once for its class: an order Interview, owned by a user who isn't a
superuser and shared with the account, an LLMClient of the owner's and one of another user's, two finished runs and
one in progress, and a stranger from another account who may not read the Interview. One of the finished runs
answers with a formula, which the CSV must defuse. :func:`order_record` writes a finished run's record.
"""

import secrets
from decimal import Decimal

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    InterviewRecord,
    InterviewRecordAnswer,
    InterviewRecordOrder,
    InterviewRecordOrderLine,
    InterviewRecordSubmission,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.unittest.base_classes import SmarterTestBase


def order_record(interview: Interview, run: int, quantity: int, other: str = "Ada") -> InterviewRecord:
    """A finished order's record: some Margheritas, delivered to an address."""
    price = Decimal("12.5")
    line = InterviewRecordOrderLine(item="Margherita", quantity=quantity, price=price, total=price * quantity)
    record = InterviewRecord(
        interview=str(interview.name),
        version="1.0.0",
        mode="order",
        run=run,
        answers=[
            InterviewRecordAnswer(step="pizzas", question="Which pizzas would you like?", picks=["Margherita"]),
            InterviewRecordAnswer(step="address", question="Where should we deliver it?", other=other),
        ],
        order=InterviewRecordOrder(currency="EUR", lines=[line], total=line.total),
        submission=InterviewRecordSubmission(tool="place_order", status="accepted"),
    )
    return record


class InterviewReportsTestBase(TestAccountMixin, SmarterTestBase):
    """An order's runs, in the LLMClients of its owner and of another user who may read it."""

    owner_profile: UserProfile
    other_user: User
    other_profile: UserProfile
    stranger: User
    stranger_profile: UserProfile
    interview: Interview
    owner_llmclient: LLMClient
    other_llmclient: LLMClient
    finished: InterviewSession
    other_finished: InterviewSession
    in_progress: InterviewSession

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prefix = f"test_interview_reports_{secrets.token_hex(4)}"
        # the Interview's owner, who isn't a superuser, and another user of the account, who uses it too.
        cls.owner_profile = cls.non_admin_user_profile
        cls.other_user, _, cls.other_profile = mortal_user_factory(account=cls.account)
        cls.stranger, _, cls.stranger_profile = mortal_user_factory()
        cls.interview = interview_of("order.yaml")
        cls.interview.name = f"{prefix}_order"
        cls.interview.user_profile = cls.owner_profile
        cls.interview.sharing = Interview.SharingChoices.SHARED
        cls.interview.save()
        cls.owner_llmclient = LLMClient.objects.create(
            name=f"{prefix}_owner", user_profile=cls.owner_profile, interview=cls.interview
        )
        cls.other_llmclient = LLMClient.objects.create(
            name=f"{prefix}_other", user_profile=cls.other_profile, interview=cls.interview
        )
        cls.finished = cls.make_run(cls.owner_llmclient, cls.owner_profile, quantity=2)
        cls.other_finished = cls.make_run(cls.other_llmclient, cls.other_profile, quantity=1, other="=HYPERLINK(1)")
        cls.in_progress = cls.make_run(cls.owner_llmclient, cls.owner_profile, quantity=None)

    @classmethod
    def make_run(
        cls, llmclient: LLMClient, user_profile: UserProfile, quantity, other: str = "Ada"
    ) -> InterviewSession:
        """A run in a chat session of an LLMClient: finished with an order of a quantity, or in progress for None."""
        prompt = Prompt.objects.create(
            name=f"{llmclient.name}_{secrets.token_hex(4)}",
            session_key=secrets.token_hex(32),
            llmclient=llmclient,
            user_profile=user_profile,
            ip_address="192.168.1.1",
            user_agent="Mozilla/5.0",
            url="https://www.example.com/",
        )
        run = InterviewSession.objects.create(prompt=prompt, interview=cls.interview)
        if quantity is None:
            return run
        run.status = InterviewSession.Statuses.FINISHED
        run.finished_at = timezone.now()
        run.result = order_record(cls.interview, run.pk, quantity, other).model_dump(mode="json")
        run.save()
        return run

    @classmethod
    def tearDownClass(cls):
        try:
            Prompt.objects.filter(llmclient__in=[cls.owner_llmclient, cls.other_llmclient]).delete()
            cls.owner_llmclient.delete()
            cls.other_llmclient.delete()
            cls.interview.delete()
            UserProfile.objects.filter(pk__in=[cls.other_profile.pk, cls.stranger_profile.pk]).delete()
            cls.stranger_profile.account.delete()
            cls.other_user.delete()
            cls.stranger.delete()
        finally:
            super().tearDownClass()
