"""Test who sees a Guardrail's events: :func:`smarter.apps.backoffice.guardrail.services.visibility.visible_events`."""

from django.contrib.auth.models import AnonymousUser
from django.urls import reverse
from rest_framework.test import APIClient

from smarter.apps.backoffice.guardrail.api.v1.urls import (
    GuardrailApiV1ReverseViews as Names,
)
from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.guardrail.services.visibility import (
    may_review,
    reviewable_events,
    visible_events,
)
from smarter.apps.backoffice.guardrail.tests.event_fixtures import (
    PROMPT,
    GuardrailEventsTestBase,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType


class TestEventVisibility(GuardrailEventsTestBase):
    """A prompt that a Guardrail excerpts is seen by those who manage the LLMClient or Proxy, not the Guardrail."""

    def v1_events(self, user: User) -> list[SmarterDictType]:
        """The shared Guardrail's events, as the v1 api returns them to a user."""
        client = APIClient()
        client.force_login(user)
        self.addCleanup(client.logout)
        url = reverse(f"{Names.namespace}:{Names.events_by_id}", kwargs={"guardrail_id": self.shared_guardrail.pk})
        response = client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["events"]

    def test_v1_hides_other_accounts_prompts_from_the_guardrails_owner(self):
        """The owner of a shared Guardrail doesn't read the prompts of another account that uses it."""
        readable = Guardrail.objects.with_read_permission_for(self.member_user)
        self.assertIn(self.shared_guardrail, readable)
        event = self.trigger(self.shared_guardrail)
        self.assertEqual(event.excerpt, PROMPT)
        self.assertEqual(self.v1_events(self.org_user), [])
        self.assertEqual([row["id"] for row in self.v1_events(self.admin_user)], [event.pk])

    def test_v1_shows_the_guardrails_owner_their_own_prompts(self):
        own = self.trigger(self.shared_guardrail, proxy=self.proxy, account=self.org_account)
        self.trigger(self.shared_guardrail)
        self.assertEqual([row["id"] for row in self.v1_events(self.org_user)], [own.pk])

    def sees(self, user, event: GuardrailEvent) -> bool:
        """Whether a user sees an event."""
        return visible_events(user).filter(pk=event.pk).exists()

    def test_events_of_an_llmclient(self):
        """Its owner, their account's administrator and a superuser see them, and nobody else."""
        event = self.trigger(self.shared_guardrail)
        for user in (self.member_user, self.dept_admin_user, self.admin_user):
            self.assertTrue(self.sees(user, event), user)
        for user in (self.peer_user, self.org_user):
            self.assertFalse(self.sees(user, event), user)
        self.assertFalse(self.sees(AnonymousUser(), event))
        self.assertFalse(self.sees(None, event))

    def test_events_of_a_private_llmclient(self):
        """Its owner, a superuser and their account's administrator see them, and not a colleague."""
        llmclient = LLMClient.objects.create(name="test_events_private", user_profile=self.member_profile)
        self.addCleanup(llmclient.delete)
        event = self.trigger(self.shared_guardrail, llmclient=llmclient)
        for user in (self.member_user, self.dept_admin_user, self.admin_user):
            self.assertTrue(self.sees(user, event), user)
        self.assertFalse(self.sees(self.peer_user, event))
        manageable = LLMClient.objects.filter(pk=llmclient.pk).with_ownership_permission_for(self.dept_admin_user)  # type: ignore[attr-defined]
        self.assertFalse(manageable.exists())

    def test_events_of_a_proxy(self):
        """The Proxy's owner sees them, and so does the administrator of the account that sent the request."""
        event = self.trigger(self.shared_guardrail, proxy=self.proxy, account=self.dept_account)
        for user in (self.org_user, self.dept_admin_user, self.admin_user):
            self.assertTrue(self.sees(user, event), user)
        for user in (self.member_user, self.peer_user, self.non_admin_user):
            self.assertFalse(self.sees(user, event), user)

    def test_events_of_a_deleted_source(self):
        """Once the LLMClient is deleted, only a superuser sees its events."""
        llmclient = LLMClient.objects.create(name="test_events_deleted", user_profile=self.member_profile)
        event = self.trigger(self.shared_guardrail, llmclient=llmclient)
        llmclient.delete()
        self.assertTrue(self.sees(self.admin_user, event))
        for user in (self.member_user, self.dept_admin_user, self.org_user):
            self.assertFalse(self.sees(user, event), user)

    def reviews(self, user, event: GuardrailEvent) -> bool:
        """Whether a user may review an event."""
        return reviewable_events(user).filter(pk=event.pk).exists()

    def test_who_reviews(self):
        """An administrator of the event's account, or a superuser, and not the LLMClient's owner."""
        event = self.trigger(self.shared_guardrail)
        for user in (self.dept_admin_user, self.admin_user):
            self.assertTrue(self.reviews(user, event), user)
        for user in (self.member_user, self.peer_user, self.org_user):
            self.assertFalse(self.reviews(user, event), user)
        self.assertFalse(self.reviews(AnonymousUser(), event))
        self.assertFalse(may_review(self.member_user))
        self.assertFalse(may_review(AnonymousUser()))
        self.assertTrue(may_review(self.dept_admin_user))
        self.assertTrue(may_review(self.admin_user))

    def test_who_reviews_a_proxys_events(self):
        """The administrators of the Proxy's account, and of the account that sent the request."""
        event = self.trigger(self.shared_guardrail, proxy=self.proxy, account=self.dept_account)
        for user in (self.org_user, self.dept_admin_user):
            self.assertTrue(self.reviews(user, event), user)
        self.assertFalse(self.reviews(self.member_user, event))

    def test_an_administrator_elsewhere_does_not_review(self):
        """Administering one account gives no say in another, where the user owns an LLMClient as a member."""
        profile = UserProfile.objects.create(
            name="test_events_org_member", user=self.org_user, account=self.dept_account, is_test=True
        )
        self.addCleanup(profile.delete)
        llmclient = LLMClient.objects.create(name="test_events_elsewhere", user_profile=profile)
        self.addCleanup(llmclient.delete)
        event = self.trigger(self.shared_guardrail, llmclient=llmclient)
        self.assertTrue(self.sees(self.org_user, event))
        self.assertFalse(self.reviews(self.org_user, event))
