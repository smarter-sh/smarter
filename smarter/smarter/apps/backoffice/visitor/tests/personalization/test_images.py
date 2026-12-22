"""Test :mod:`smarter.apps.backoffice.visitor.personalization.images`."""

from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.visitor.dossiers.content import content_key
from smarter.apps.backoffice.visitor.models import ContentDossier
from smarter.apps.backoffice.visitor.personalization import images
from smarter.apps.backoffice.visitor.personalization.context import (
    Preference,
    VisitorProfile,
)
from smarter.apps.backoffice.visitor.personalization.images import (
    image_score,
    known_traits,
    rank_images,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient

LAKE = "https://photos.example.com/lake.jpg"
"""An image that somebody voted on, so its dossier knows it is a landscape."""

CAT = "https://cats.example.org/cat.jpg"
"""An image from a site that the visitor disliked."""

TREE = "https://elsewhere.example.net/tree.jpg"
"""An image that the profile knows nothing about."""


class TestImageRanking(TestAccountMixin):
    """Test ranking image search results for a visitor."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_ranking_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(ContentDossier.objects.filter(llmclient=self.llmclient).delete)
        ContentDossier.objects.create(
            llmclient=self.llmclient,
            content_key=content_key(ContentDossier.Kinds.IMAGE.value, LAKE),
            kind=ContentDossier.Kinds.IMAGE,
            url=LAKE,
            traits={"subject": ["landscape"], "site": ["example.com"]},
            analyzed_at=timezone.now(),
        )
        # a dossier that waits for its analysis says nothing yet.
        ContentDossier.objects.create(
            llmclient=self.llmclient,
            content_key=content_key(ContentDossier.Kinds.IMAGE.value, TREE),
            kind=ContentDossier.Kinds.IMAGE,
            url=TREE,
            traits={"subject": ["landscape"]},
        )
        preferences = (
            Preference(trait="subject", value="landscape", likes=3, dislikes=0),
            Preference(trait="site", value="example.org", likes=0, dislikes=2),
        )
        self.profile = VisitorProfile(llmclient_id=self.llmclient.pk, visitor_id=1, preferences=preferences)

    def test_known_traits(self):
        traits = known_traits(self.llmclient.pk, [LAKE, CAT, TREE])
        self.assertEqual(traits, {LAKE: {"subject": ["landscape"], "site": ["example.com"]}})

    def test_image_score(self):
        self.assertEqual(image_score(self.profile, LAKE, {"subject": ["landscape"]}), 3)
        self.assertEqual(image_score(self.profile, CAT, None), -2)
        self.assertEqual(image_score(self.profile, TREE, None), 0)

    def test_the_best_first_without_exploration(self):
        with patch.object(images, "EXPLORATION_RATE", 0):
            ranked = rank_images([CAT, TREE, LAKE], lambda url: url, self.profile)
        self.assertEqual(ranked, [LAKE, TREE, CAT])

    def test_exploration_picks_at_random(self):
        """Each pick is a discovery when the dice say so, and the results are the same images, each once."""
        with (
            patch.object(images, "EXPLORATION_RATE", 1),
            patch.object(images._random, "randrange", side_effect=lambda length: length - 1),
        ):
            ranked = rank_images([CAT, TREE, LAKE], lambda url: url, self.profile)
        self.assertEqual(ranked, [CAT, TREE, LAKE])
        no_urls: list[str] = []
        self.assertEqual(rank_images(no_urls, lambda url: url, self.profile), [])
