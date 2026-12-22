"""
Ranking image search results by what a visitor liked, with room for images they haven't seen the like of.

An image search tool finds more images than it shows, and shows the first ones that load. For a visitor without a
profile, it shuffles them, so that the same search shows a different selection each time. For a visitor with one, it
puts first the images whose traits they liked, with :func:`rank_images`.

The ranking reads only what is known about an image without an LLM, because it runs while the person waits:

- **its site**, from its url (:func:`~smarter.apps.backoffice.visitor.dossiers.image_urls.site_of`), against the visitor's ``site``
  preferences;
- **its dossier's labels**, when somebody already voted on the same image in this LLMClient, so that its subject,
  style, mood and quality are known.

An image's score is the sum of the visitor's lean, likes less dislikes, on each of those traits' values. Images that
score the same are in random order.

Ranking only by what someone liked before would show them more of the same, and never learn whether they'd like
something else. So each pick, with the chance :data:`EXPLORATION_RATE`, takes a random image from the rest instead of
the best one: about one image in five is a discovery, whose votes teach the profile something new.
"""

import random
from collections.abc import Callable
from typing import Optional, TypeVar

from smarter.apps.backoffice.visitor.dossiers.content import content_key
from smarter.apps.backoffice.visitor.dossiers.image_urls import site_of
from smarter.apps.backoffice.visitor.models import ContentDossier

from .context import VisitorProfile

EXPLORATION_RATE = 0.2
"""The chance that a pick is a random image rather than the best-ranked one: about one in five."""

_random = random.SystemRandom()
"""The source of the random picks and of the order of ties."""

Item = TypeVar("Item")
"""A search result: anything with an image's url, e.g. the image search tool's ``ImageResult``."""


def known_traits(llmclient_id: int, urls: list[str]) -> dict[str, dict[str, list[str]]]:
    """
    Return the labels of the images that already have an analyzed dossier in the LLMClient.

    :param llmclient_id: The LLMClient's id.
    :param urls: The images' urls.
    :returns: Each url that has an analyzed dossier, and its dossier's traits. One query, whatever the number of urls.
    """
    url_by_key: dict[str, str] = {}
    for url in urls:
        key = content_key(ContentDossier.Kinds.IMAGE.value, url)
        url_by_key[key] = url
    dossiers = ContentDossier.objects.filter(
        llmclient_id=llmclient_id, content_key__in=list(url_by_key), analyzed_at__isnull=False
    ).values_list("content_key", "traits")
    traits_by_url: dict[str, dict[str, list[str]]] = {}
    for key, traits in dossiers:
        traits_by_url[url_by_key[key]] = traits or {}
    return traits_by_url


def image_score(profile: VisitorProfile, url: str, traits: Optional[dict[str, list[str]]]) -> int:
    """
    Return how much a visitor is expected to like an image.

    :param profile: The visitor's profile.
    :param url: The image's url.
    :param traits: Its dossier's traits, or None for an image that nobody has voted on.
    :returns: The sum of the visitor's lean on each of the image's known traits' values: above 0 for an image like
        those they liked, below 0 for one like those they disliked, 0 for one that the profile knows nothing about.
    """
    score = 0
    site = site_of(url)
    if site is not None:
        score += profile.net("site", site)
    for trait, values in (traits or {}).items():
        for value in values:
            score += profile.net(trait, value)
    return score


def rank_images(items: list[Item], url_of: Callable[[Item], str], profile: VisitorProfile) -> list[Item]:
    """
    Return search results in the order to show them to a visitor: the best for them first, with some discoveries.

    :param items: The search results.
    :param url_of: Returns a result's image url.
    :param profile: The visitor's profile.
    :returns: The same results, reordered.
    """
    urls = [url_of(item) for item in items]
    traits_by_url = known_traits(profile.llmclient_id, urls)
    # shuffled first, so that the stable sort below leaves the images that score the same in random order.
    remaining = list(items)
    _random.shuffle(remaining)
    remaining.sort(key=lambda item: image_score(profile, url_of(item), traits_by_url.get(url_of(item))), reverse=True)
    ranked: list[Item] = []
    while remaining:
        if _random.random() < EXPLORATION_RATE:
            index = _random.randrange(len(remaining))
        else:
            index = 0
        ranked.append(remaining.pop(index))
    return ranked


__all__ = ["EXPLORATION_RATE", "image_score", "known_traits", "rank_images"]
