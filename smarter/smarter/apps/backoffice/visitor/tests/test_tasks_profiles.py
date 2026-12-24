"""Test the Celery tasks of the visitors' profiles: see :mod:`smarter.apps.backoffice.visitor.tasks.profiles`."""

from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.backoffice.visitor.tasks.profiles import (
    count_visitor_profile,
    purge_visitor_profiles,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient


class TestProfileTasks(TestAccountMixin):
    """Test counting a profile after a vote, and the daily purge of expired profiles."""

    def test_count_visitor_profile(self):
        llmclient = LLMClient.objects.create(
            name=f"test_profile_task_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        now = timezone.now()
        visitor = Visitor.objects.create(llmclient=llmclient, key="t" * 64, consented_at=now, last_seen_at=now)
        with patch("smarter.apps.backoffice.visitor.tasks.profiles.count_profile", return_value=4) as count:
            self.assertEqual(count_visitor_profile(visitor.pk), 4)
        self.assertEqual(count.call_args.args[0].pk, visitor.pk)
        visitor.delete()
        # a visitor who was forgotten in the meantime has no profile to count.
        self.assertEqual(count_visitor_profile(visitor.pk), 0)

    def test_purge_visitor_profiles(self):
        with patch("smarter.apps.backoffice.visitor.tasks.profiles.purge_expired_visitors", return_value=2) as purge:
            self.assertEqual(purge_visitor_profiles(), 2)
        purge.assert_called_once_with()
