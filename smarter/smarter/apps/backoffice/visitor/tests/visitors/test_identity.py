"""Test :mod:`smarter.apps.backoffice.visitor.visitors.identity`."""

from smarter.apps.backoffice.visitor.tests.visitors.base import (
    VISITOR_ID,
    VisitorsTestBase,
    chat_request,
)
from smarter.apps.backoffice.visitor.visitors.identity import (
    consented_visitor_id,
    requested_visitor_key,
    visitor_key,
)
from smarter.apps.frontoffice.llmclient.end_users import end_user_key


class TestIdentity(VisitorsTestBase):
    """Test the visitor's id, consent, and the keyed hash that stands for them."""

    def test_visitor_key(self):
        """The key is a keyed hash of the LLMClient and the id, so a visitor of two LLMClients is two visitors."""
        key = visitor_key(self.llmclient.pk, VISITOR_ID)
        self.assertEqual(len(key), 64)
        self.assertNotIn(VISITOR_ID, key)
        self.assertEqual(key, visitor_key(self.llmclient.pk, VISITOR_ID))
        self.assertNotEqual(key, visitor_key(self.llmclient.pk + 1, VISITOR_ID))
        self.assertNotEqual(key, end_user_key(self.llmclient.pk, VISITOR_ID))

    def test_consented_visitor_id(self):
        self.assertEqual(consented_visitor_id(chat_request()), VISITOR_ID)
        self.assertIsNone(consented_visitor_id(chat_request(None)))
        self.assertIsNone(consented_visitor_id(chat_request("  ")))
        for bad in ("short", "has spaces in it, so no", "x" * 129, "semi;colons;are;not;ids"):
            with self.subTest(bad=bad):
                self.assertIsNone(consented_visitor_id(chat_request(bad)))

    def test_requested_visitor_key(self):
        """A signed-in user is their end_user hash, an anonymous visitor their id's hash, and consent comes first."""
        self.assertEqual(
            requested_visitor_key(chat_request(), self.llmclient, ""), visitor_key(self.llmclient.pk, VISITOR_ID)
        )
        self.assertEqual(requested_visitor_key(chat_request(), self.llmclient, "e" * 64), "e" * 64)
        self.assertIsNone(requested_visitor_key(chat_request(None), self.llmclient, "e" * 64))
