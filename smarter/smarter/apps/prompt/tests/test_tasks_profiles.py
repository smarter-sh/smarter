"""Test the Celery tasks of the visitors' profiles: see :mod:`smarter.apps.prompt.tasks.profiles`."""

from unittest.mock import patch

from smarter.apps.prompt.tasks.profiles import purge_visitor_profiles
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestProfileTasks(SmarterTestBase):
    """Test the daily purge of expired profiles."""

    def test_purge_visitor_profiles(self):
        with patch("smarter.apps.prompt.tasks.profiles.purge_expired_visitors", return_value=2) as purge:
            self.assertEqual(purge_visitor_profiles(), 2)
        purge.assert_called_once_with()
