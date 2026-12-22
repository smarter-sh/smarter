"""Test :mod:`smarter.apps.backoffice.visitor.visitors.retention`."""

from datetime import timedelta

from django.utils import timezone

from smarter.apps.backoffice.prompt.models.prompt import (
    get_cached_prompt_by_session_key,
)
from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.backoffice.visitor.tests.visitors.base import (
    OTHER_VISITOR_ID,
    VisitorsTestBase,
    chat_request,
)
from smarter.apps.backoffice.visitor.visitors.retention import (
    purge_expired_visitors,
    retention_days,
)
from smarter.apps.backoffice.visitor.visitors.sessions import link_visitor
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.profile import (
    DEFAULT_RETENTION_DAYS,
)


class TestRetention(VisitorsTestBase):
    """Test deleting the visitors whose retention period has ended."""

    def test_retention_days(self):
        self.assertEqual(retention_days(self.llmclient), 30)
        self.llmclient.profile = None
        self.assertEqual(retention_days(self.llmclient), DEFAULT_RETENTION_DAYS)

    def test_purge_expired_visitors(self):
        prompt = self.create_prompt()
        expired = link_visitor(chat_request(), prompt)
        current = link_visitor(chat_request(OTHER_VISITOR_ID), self.create_prompt())
        assert expired is not None and current is not None
        Visitor.objects.filter(pk=expired.pk).update(last_seen_at=timezone.now() - timedelta(days=31))
        Visitor.objects.filter(pk=current.pk).update(last_seen_at=timezone.now() - timedelta(days=29))
        get_cached_prompt_by_session_key(prompt.session_key)
        self.assertEqual(purge_expired_visitors(), 1)
        self.assertFalse(Visitor.objects.filter(pk=expired.pk).exists())
        self.assertTrue(Visitor.objects.filter(pk=current.pk).exists())
        self.assertIsNone(get_cached_prompt_by_session_key(prompt.session_key).visitor)
        self.assertEqual(purge_expired_visitors(), 0)
