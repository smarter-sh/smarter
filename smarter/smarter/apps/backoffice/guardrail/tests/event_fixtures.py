"""
The accounts, Guardrails, LLMClients and events of the tests of who sees a guardrail's events, and of its reports.

The events are recorded as production records them: by running a
:class:`~smarter.apps.backoffice.guardrail.services.GuardrailPipeline` on a prompt, with a fake LLM provider.
"""

from datetime import timedelta

from django.utils import timezone

from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.apps.backoffice.guardrail.tests.base_classes import (
    GuardrailTestBase,
    fake_client,
    input_messages,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient

PROMPT = "My forbidden plan is to leave on Friday."
"""A prompt that triggers the judge, whose event's excerpt is the whole prompt."""


class GuardrailEventsTestBase(GuardrailTestBase):
    """
    An organization, whose Guardrail is shared with a department that uses it.

    - The organization's administrator, :attr:`org_profile`, owns :attr:`shared_guardrail`, an LLM judge that flags.
      The organization shares its resources with its departments.
    - The department's :attr:`member_profile` owns :attr:`llmclient`, which the Guardrail screens. Its administrator is
      :attr:`dept_admin_profile`, and :attr:`peer_profile` is another of its users, who owns nothing.
    - :attr:`proxy` is the organization's, and the department sends requests to it.

    None of them is a superuser. :attr:`admin_user`, of the test account, is.
    """

    org_user: User
    org_account: Account
    org_profile: UserProfile
    member_user: User
    dept_account: Account
    member_profile: UserProfile
    dept_admin_user: User
    dept_admin_profile: UserProfile
    peer_user: User
    peer_profile: UserProfile
    shared_guardrail: Guardrail
    llmclient: LLMClient
    provider: Provider
    proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.org_user, cls.org_account, cls.org_profile = mortal_user_factory()
        cls.member_user, cls.dept_account, cls.member_profile = mortal_user_factory()
        cls.dept_admin_user, _, cls.dept_admin_profile = mortal_user_factory(account=cls.dept_account)
        cls.peer_user, _, cls.peer_profile = mortal_user_factory(account=cls.dept_account)
        for profile in (cls.org_profile, cls.dept_admin_profile):
            profile.is_account_admin = True
            profile.save()
        cls.org_account.share_scope = cls.org_account
        cls.org_account.save()
        cls.dept_account.parent = cls.org_account
        cls.dept_account.save()
        cls.shared_guardrail = cls.create_guardrail(
            "test_events_shared_judge",
            user_profile=cls.org_profile,
            strategy="llm_judge",
            config={"judgePrompt": "Judge {text}"},
            threshold=0.8,
            action="flag",
        )
        cls.llmclient = LLMClient.objects.create(
            sharing="shared", name="test_events_llmclient", user_profile=cls.member_profile
        )
        cls.provider = Provider.objects.create(
            name=f"test_events_provider_{cls.hash_suffix}",
            user_profile=cls.org_profile,
            base_url="https://provider.example.com/v1/",
        )
        cls.proxy = Proxy.objects.create(name="test_events_proxy", user_profile=cls.org_profile, provider=cls.provider)

    @classmethod
    def tearDownClass(cls):
        try:
            GuardrailEvent.objects.filter(llmclient=cls.llmclient).delete()
            GuardrailEvent.objects.filter(proxy=cls.proxy).delete()
            Proxy.objects.filter(pk=cls.proxy.pk).delete()
            Provider.objects.filter(pk=cls.provider.pk).delete()
            GuardrailEvent.objects.filter(guardrail__user_profile=cls.org_profile).delete()
            LLMClient.objects.filter(pk=cls.llmclient.pk).delete()
            Guardrail.objects.filter(user_profile=cls.org_profile).delete()
            factory_account_teardown(cls.peer_user, None, cls.peer_profile)
            factory_account_teardown(cls.dept_admin_user, None, cls.dept_admin_profile)
            factory_account_teardown(cls.member_user, cls.dept_account, cls.member_profile)
            factory_account_teardown(cls.org_user, cls.org_account, cls.org_profile)
        finally:
            super().tearDownClass()

    def flag(self, guardrail: Guardrail, text: str = PROMPT, days_old: int = 0, **source) -> GuardrailEvent:
        """
        :meth:`trigger` a Guardrail some days ago.

        :param days_old: How many days ago.
        """
        event = self.trigger(guardrail, text, **source)
        if days_old:
            created_at = timezone.now() - timedelta(days=days_old)
            GuardrailEvent.objects.filter(pk=event.pk).update(created_at=created_at)
            event.refresh_from_db()
        return event

    def trigger(self, guardrail: Guardrail, text: str = PROMPT, **source) -> GuardrailEvent:
        """
        Run a Guardrail on a prompt, and return the event that it recorded.

        :param guardrail: The Guardrail.
        :param text: The prompt, which triggers the Guardrail.
        :param source: The pipeline's source: ``llmclient``, or ``proxy`` and ``account``. The class's LLMClient by
            default.
        """
        pipeline = GuardrailPipeline([guardrail], **(source or {"llmclient": self.llmclient}))
        with fake_client():
            pipeline.run_pre(input_messages(text))
        event = GuardrailEvent.objects.filter(guardrail=guardrail).order_by("-id").first()
        assert event is not None
        self.addCleanup(GuardrailEvent.objects.filter(pk=event.pk).delete)
        return event
