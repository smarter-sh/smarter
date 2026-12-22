"""Test :mod:`smarter.apps.backoffice.visitor.profiles.counter`, without the database."""

from typing import Optional

from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.backoffice.visitor.profiles.counter import (
    MAXIMUM_ANALYSES,
    ProfileCounter,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase


def visitor(profile: Optional[SmarterDictType]) -> Visitor:
    """An unsaved visitor of an unsaved LLMClient with a profile setting, which the counter reads without the database."""
    llmclient = LLMClient(name="test_counter", profile=profile)
    return Visitor(llmclient=llmclient)


class TestProfileCounter(SmarterTestBase):
    """Test counting votes on traits' values into a visitor's preferences."""

    def test_a_new_counter(self):
        counter = ProfileCounter(visitor({"enabled": True, "rankedTools": ["search_images"]}))
        self.assertEqual(counter.ranked_tools, ["search_images"])
        self.assertEqual(counter.analyses_left, MAXIMUM_ANALYSES)
        self.assertEqual(counter.preferences(), [])

    def test_an_llmclient_that_no_longer_profiles_ranks_no_tools(self):
        self.assertEqual(ProfileCounter(visitor(None)).ranked_tools, [])

    def test_likes_and_dislikes_become_one_row_per_value(self):
        counter = ProfileCounter(visitor({"enabled": True}))
        counter.count("tone", "warm", liked=True)
        counter.count("tone", "warm", liked=True)
        counter.count("tone", "warm", liked=False)
        counter.count("length", "short", liked=False)
        rows = counter.preferences()
        counts = [(row.trait, row.value, row.likes, row.dislikes) for row in rows]
        self.assertEqual(counts, [("length", "short", 0, 1), ("tone", "warm", 2, 1)])

    def test_long_traits_and_values_fit_their_columns(self):
        counter = ProfileCounter(visitor({"enabled": True}))
        counter.count("t" * 300, "v" * 300, liked=True)
        row = counter.preferences()[0]
        self.assertEqual((len(row.trait), len(row.value)), (255, 255))
