"""
Test :mod:`smarter.apps.backoffice.guardrail.admin`.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import Client, RequestFactory

from smarter.apps.backoffice.guardrail.admin import GuardrailAdmin, GuardrailEventAdmin
from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.core.account.admin.site import smarter_restricted_admin_site
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .base_classes import GuardrailTestBase


def event(guardrail=None, llmclient=None, name="x") -> GuardrailEvent:
    """Create a GuardrailEvent."""
    return GuardrailEvent.objects.create(
        guardrail=guardrail,
        llmclient=llmclient,
        guardrail_name=name,
        stage="input",
        category="pii",
        strategy="detector",
        action="flag",
        mode="enforce",
        disposition="flagged",
    )


class TestGuardrailAdmin(GuardrailTestBase):
    """Test the Guardrail and GuardrailEvent ModelAdmins."""

    def request(self, user=None):
        request = RequestFactory().get("/admin/")
        request.user = user or self.admin_user
        return request

    def model_admin(self, model):
        return smarter_restricted_admin_site._registry[model]  # pylint: disable=W0212

    def mark_reviewed(self, request, e: GuardrailEvent) -> None:
        """Run the admin's mark_reviewed action on an event, without its message."""
        model_admin = self.model_admin(GuardrailEvent)
        assert isinstance(model_admin, GuardrailEventAdmin)
        with patch.object(model_admin, "message_user"):
            model_admin.mark_reviewed(request, GuardrailEvent.objects.filter(pk=e.pk))

    def test_registered(self):
        """Test that the ModelAdmins are registered."""
        self.assertIsInstance(self.model_admin(Guardrail), GuardrailAdmin)
        self.assertIsInstance(self.model_admin(GuardrailEvent), GuardrailEventAdmin)

    def test_guardrail_queryset(self):
        """Test that a user administers their own Guardrails, and an anonymous user none."""
        own = self.new_guardrail("test_admin_own", user_profile=self.non_admin_user_profile)
        admin_owned = self.new_guardrail("test_admin_admin_owned")
        qs = self.model_admin(Guardrail).get_queryset(self.request(self.non_admin_user))
        self.assertIn(own, qs)
        self.assertNotIn(admin_owned, qs)
        self.assertFalse(self.model_admin(Guardrail).get_queryset(self.request(AnonymousUser())).exists())

    def test_event_queryset(self):
        """Test that a user sees the events of their own LLMClients, and not of their Guardrails elsewhere."""
        own = self.new_guardrail("test_admin_event_own", user_profile=self.non_admin_user_profile)
        other = self.new_guardrail("test_admin_event_other")
        llmclient = LLMClient.objects.create(
            name="test_admin_event_llmclient", user_profile=self.non_admin_user_profile
        )
        self.addCleanup(llmclient.delete)
        own_event, other_event, llmclient_event = event(own), event(other), event(None, llmclient)
        self.addCleanup(GuardrailEvent.objects.filter(pk=llmclient_event.pk).delete)
        qs = self.model_admin(GuardrailEvent).get_queryset(self.request(self.non_admin_user))
        self.assertNotIn(own_event, qs)
        self.assertIn(llmclient_event, qs)
        self.assertNotIn(other_event, qs)

    def test_event_review(self):
        """Test that events are read only, except reviewed, cannot be added, and can be marked reviewed."""
        model_admin = self.model_admin(GuardrailEvent)
        readonly = model_admin.get_readonly_fields(self.request())
        self.assertNotIn("reviewed", readonly)
        self.assertIn("excerpt", readonly)
        self.assertFalse(model_admin.has_add_permission(self.request()))
        g = self.new_guardrail("test_admin_review")
        e = event(g)
        request = self.request()
        self.mark_reviewed(request, e)
        e.refresh_from_db()
        self.assertTrue(e.reviewed)
        self.assertEqual(e.reviewed_by, self.admin_user)
        self.assertIsNotNone(e.reviewed_at)

    def test_event_review_in_the_form(self):
        """Test that ticking reviewed records who and when, that unticking it clears them, and saving alone neither."""
        e = event(self.new_guardrail("test_admin_review_form"))
        client = Client()
        client.force_login(self.admin_user)
        self.addCleanup(client.logout)
        path = f"/admin/guardrail/guardrailevent/{e.pk}/change/"
        self.assertEqual(client.post(path, {"reviewed": "on"}).status_code, 302)
        e.refresh_from_db()
        self.assertEqual(e.reviewed_by, self.admin_user)
        reviewed_at = e.reviewed_at
        self.assertIsNotNone(reviewed_at)
        client.post(path, {"reviewed": "on"})
        e.refresh_from_db()
        self.assertEqual(e.reviewed_at, reviewed_at)
        client.post(path, {})
        e.refresh_from_db()
        self.assertFalse(e.reviewed)
        self.assertIsNone(e.reviewed_by)
        self.assertIsNone(e.reviewed_at)

    def test_event_review_by_the_llmclients_owner(self):
        """Test that the owner of an LLMClient sees its events in the admin, and can't mark them as reviewed."""
        llmclient = LLMClient.objects.create(name="test_admin_owner", user_profile=self.non_admin_user_profile)
        self.addCleanup(llmclient.delete)
        e = event(None, llmclient)
        self.addCleanup(GuardrailEvent.objects.filter(pk=e.pk).delete)
        model_admin = self.model_admin(GuardrailEvent)
        request = self.request(self.non_admin_user)
        self.assertIn(e, model_admin.get_queryset(request))
        self.assertIn("reviewed", model_admin.get_readonly_fields(request, e))
        self.assertNotIn("reviewed", model_admin.get_readonly_fields(self.request(), e))
        self.mark_reviewed(request, e)
        e.refresh_from_db()
        self.assertFalse(e.reviewed)

    def test_changelists(self):
        """Test that the admin user can open both changelists."""
        client = Client()
        client.force_login(self.admin_user)
        self.addCleanup(client.logout)
        self.new_guardrail("test_admin_changelist")
        self.assertEqual(client.get("/admin/guardrail/guardrail/").status_code, 200)
        self.assertEqual(client.get("/admin/guardrail/guardrailevent/").status_code, 200)
