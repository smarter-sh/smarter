"""Test :mod:`smarter.apps.backoffice.visitor.visitors.forgetting`."""

from smarter.apps.backoffice.prompt.models.prompt import (
    get_cached_prompt_by_session_key,
)
from smarter.apps.backoffice.visitor.models import Visitor, VisitorPreference
from smarter.apps.backoffice.visitor.tests.visitors.base import (
    OTHER_VISITOR_ID,
    VisitorsTestBase,
    chat_request,
)
from smarter.apps.backoffice.visitor.visitors.forgetting import forget_visitor
from smarter.apps.backoffice.visitor.visitors.sessions import link_visitor


class TestForgetting(VisitorsTestBase):
    """Test forget me."""

    def test_forget_visitor(self):
        """Forgetting deletes the visitor and their profile, and leaves their sessions."""
        prompt = self.create_prompt()
        visitor = link_visitor(chat_request(), prompt)
        assert visitor is not None
        VisitorPreference.objects.create(visitor=visitor, trait="tone", value="warm", likes=3)
        get_cached_prompt_by_session_key(prompt.session_key)
        self.assertTrue(forget_visitor(chat_request(), self.llmclient, ""))
        self.assertFalse(Visitor.objects.filter(pk=visitor.pk).exists())
        self.assertFalse(VisitorPreference.objects.filter(visitor_id=visitor.pk).exists())
        prompt.refresh_from_db()
        self.assertIsNone(prompt.visitor)
        self.assertIsNone(get_cached_prompt_by_session_key(prompt.session_key).visitor)
        # nothing is left to forget.
        self.assertFalse(forget_visitor(chat_request(), self.llmclient, ""))

    def test_forget_needs_the_visitor(self):
        link_visitor(chat_request(), self.create_prompt())
        self.assertFalse(forget_visitor(chat_request(None), self.llmclient, ""))
        self.assertFalse(forget_visitor(chat_request(OTHER_VISITOR_ID), self.llmclient, ""))
        self.assertEqual(Visitor.objects.filter(llmclient=self.llmclient).count(), 1)
