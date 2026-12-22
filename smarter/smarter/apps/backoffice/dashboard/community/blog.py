"""
The newest posts and announcements of the platform's blog, for the dashboard's Latest Blog Posts and Latest Releases widgets.

The blog is ``smarter_settings.platform_branding_blog_url``, the blog that the MCP server reads too
(:func:`smarter.apps.backoffice.mcpserver.services.repositories.project_blog`), a WordPress site whose REST
api is public. Its announcements are the posts of its ``announcements`` category
(:data:`~smarter.apps.backoffice.dashboard.const.BLOG_ANNOUNCEMENTS_CATEGORY`):

- :func:`latest_blog_posts`: the newest posts outside that category, or every post if the blog
  has no such category.
- :func:`latest_announcements`: the newest posts in it, or none.

Each WordPress request is cached with ``@cache_results``, the posts for an hour and the category's
id for a day, so the app asks the blog at most once an hour, whoever opens the dashboard. A failed
request is never cached: it is logged, and the widget gets an empty list, and hides itself.

The url is the platform's configured blog, not a user-supplied one, so the requests do not go
through :mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`, as the blog's indexer's don't.
"""

import html
from datetime import datetime, timezone
from typing import Optional

import requests
from bs4 import BeautifulSoup
from cache_results import cache_results
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from smarter.apps.backoffice.dashboard.community.models import BlogPost
from smarter.apps.backoffice.dashboard.const import (
    BLOG_ANNOUNCEMENTS_CATEGORY,
    BLOG_CATEGORY_CACHE_TIMEOUT,
    BLOG_EXCERPT_LENGTH,
    BLOG_POSTS_CACHE_TIMEOUT,
    BLOG_REQUEST_TIMEOUT,
    COMMUNITY_USER_AGENT,
)
from smarter.apps.backoffice.mcpserver.services.indexing.blog import WordPressRendered
from smarter.apps.backoffice.mcpserver.services.repositories import project_blog
from smarter.common.exceptions import SmarterException
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

POST_FIELDS = "id,date_gmt,link,title,excerpt"
"""The fields of a post to request, so that WordPress leaves out the rest, e.g. its content."""


class SmarterBlogFeedError(SmarterException):
    """The blog's WordPress REST api failed, or returned something that isn't a list of posts."""


class WordPressPostSummary(BaseModel):
    """
    A post, as the WordPress REST api returns it, without its content.

    Only the fields that the dashboard reads are modeled. WordPress and its plugins add others,
    which are ignored.
    """

    model_config = ConfigDict(extra="ignore")

    id: int
    """The post's WordPress id."""

    date_gmt: datetime
    """When the post was published, in UTC, without a time zone, e.g. ``2026-12-01T15:04:05``."""

    link: str
    """The post's permalink."""

    title: WordPressRendered
    """The post's title, as html."""

    excerpt: WordPressRendered
    """The beginning of the post, as html."""


class WordPressCategory(BaseModel):
    """A category, as the WordPress REST api returns it.

    Only its id is read.
    """

    model_config = ConfigDict(extra="ignore")

    id: int
    """The category's WordPress id, which the posts' ``categories`` filters use."""


WORDPRESS_POSTS = TypeAdapter(list[WordPressPostSummary])
"""Validates the WordPress REST api's posts, a JSON list, into :class:`WordPressPostSummary` objects."""

WORDPRESS_CATEGORIES = TypeAdapter(list[WordPressCategory])
"""Validates the WordPress REST api's categories, a JSON list, into :class:`WordPressCategory` objects."""


def plain_text(rendered_html: str) -> str:
    """
    Return the text of a piece of WordPress html, without its tags and entities, on one line.

    :param rendered_html: e.g. ``<p>Smarter&#8217;s new release&hellip;</p>``.
    :returns: e.g. ``Smarter’s new release…``.
    """
    soup = BeautifulSoup(rendered_html, "html.parser")
    text = soup.get_text(" ")
    unescaped = html.unescape(text)
    words = unescaped.split()
    one_line = " ".join(words)
    return one_line


def shortened(text: str, length: int) -> str:
    """
    Return a text, cut at a word to at most ``length`` characters, with an ellipsis if it was cut.

    :param text: The text.
    :param length: The most characters to return, the ellipsis included.
    :returns: The text, or its beginning and ``…``.
    """
    if len(text) <= length:
        return text
    cut = text[: length - 1]
    last_space = cut.rfind(" ")
    if last_space > 0:
        cut = cut[:last_space]
    trimmed = cut.rstrip(" .,;:")
    return trimmed + "…"


def blog_post(post: WordPressPostSummary) -> BlogPost:
    """
    Return the dashboard's :class:`~smarter.apps.backoffice.dashboard.community.models.BlogPost` of a WordPress post.

    :param post: The post.
    :returns: Its title, permalink, publication time in UTC, and the beginning of its excerpt, as plain text.
    """
    published = post.date_gmt.replace(tzinfo=timezone.utc)
    published_at = published.isoformat().replace("+00:00", "Z")
    title = plain_text(post.title.rendered)
    excerpt = plain_text(post.excerpt.rendered)
    retval = BlogPost(
        title=title,
        url=post.link,
        published_at=published_at,
        excerpt=shortened(excerpt, BLOG_EXCERPT_LENGTH),
    )
    return retval


def get_json(url: str, params: dict[str, str]) -> object:
    """
    Return the JSON of a GET request to the blog's WordPress REST api.

    :param url: The api's url, e.g. ``https://blog.smarter.sh/wp-json/wp/v2/posts``.
    :param params: The request's query.
    :returns: The response's JSON.
    :raises SmarterBlogFeedError: If the blog could not be reached, or did not answer 200 with JSON.
    """
    headers = {"Accept": "application/json", "User-Agent": COMMUNITY_USER_AGENT}
    try:
        response = requests.get(url, params=params, headers=headers, timeout=BLOG_REQUEST_TIMEOUT)
    except requests.exceptions.RequestException as e:
        raise SmarterBlogFeedError(f"{url} could not be reached: {type(e).__name__}") from e
    if response.status_code != 200:
        raise SmarterBlogFeedError(f"{url} answered HTTP {response.status_code}")
    try:
        retval = response.json()
    except ValueError as e:
        raise SmarterBlogFeedError(f"{url} did not answer JSON") from e
    return retval


@cache_results(timeout=BLOG_CATEGORY_CACHE_TIMEOUT)
def blog_category_id(blog_url: str, slug: str) -> Optional[int]:
    """
    Return the WordPress id of one of the blog's categories, by its slug.

    Cached for a day.

    :param blog_url: The blog's url, without a trailing slash, e.g. ``https://blog.smarter.sh``.
    :param slug: The category's slug, e.g. ``announcements``.
    :returns: Its id, or None if the blog has no such category, which is cached too.
    :raises SmarterBlogFeedError: If the blog failed, which is not cached.
    """
    url = f"{blog_url}/wp-json/wp/v2/categories"
    data = get_json(url, {"slug": slug, "_fields": "id"})
    try:
        categories = WORDPRESS_CATEGORIES.validate_python(data)
    except ValidationError as e:
        raise SmarterBlogFeedError(f"{url} did not answer a list of categories") from e
    if not categories:
        logger.debug("the blog has no category %s.", slug)
        return None
    return categories[0].id


@cache_results(timeout=BLOG_POSTS_CACHE_TIMEOUT)
def blog_posts(posts_api_url: str, count: int, category_id: Optional[int], in_category: bool) -> list[BlogPost]:
    """
    Return the newest published posts of the blog, in a category or outside it.

    Cached for an hour.

    :param posts_api_url: The url of the blog's posts, e.g. ``https://blog.smarter.sh/wp-json/wp/v2/posts``.
    :param count: The most posts to return.
    :param category_id: A category's WordPress id, or None for every post.
    :param in_category: Only the posts in the category if True, only those outside it if False.
    :returns: The posts, the newest first.
    :raises SmarterBlogFeedError: If the blog failed, which is not cached.
    """
    params = {
        "per_page": str(count),
        "orderby": "date",
        "order": "desc",
        "_fields": POST_FIELDS,
    }
    if category_id is not None:
        if in_category:
            params["categories"] = str(category_id)
        else:
            params["categories_exclude"] = str(category_id)
    data = get_json(posts_api_url, params)
    try:
        posts = WORDPRESS_POSTS.validate_python(data)
    except ValidationError as e:
        raise SmarterBlogFeedError(f"{posts_api_url} did not answer a list of posts") from e
    retval = [blog_post(post) for post in posts]
    return retval


def latest_posts(count: int, announcements: bool) -> list[BlogPost]:
    """
    Return the blog's newest announcements, or its newest other posts, or nothing if the blog failed.

    :param count: The most posts to return.
    :param announcements: The posts of the announcements category if True, the others if False.
    :returns: The posts, the newest first, or an empty list.
    """
    blog = project_blog()
    try:
        category_id = blog_category_id(blog.url, BLOG_ANNOUNCEMENTS_CATEGORY)
        if announcements and category_id is None:
            return []
        posts = blog_posts(blog.posts_api_url, count, category_id, announcements)
    except SmarterBlogFeedError as e:
        logger.warning("the blog's newest posts could not be read: %s", e)
        return []
    return posts


def latest_blog_posts(count: int) -> list[BlogPost]:
    """
    Return the blog's newest posts that aren't announcements, for the dashboard's Latest Blog Posts widget.

    :param count: The most posts to return.
    :returns: The posts, the newest first, or an empty list if the blog failed.
    """
    return latest_posts(count, announcements=False)


def latest_announcements(count: int) -> list[BlogPost]:
    """
    Return the blog's newest announcements, for the dashboard's Latest Releases widget.

    :param count: The most posts to return.
    :returns: The posts, the newest first, or an empty list if the blog failed or has no announcements category.
    """
    return latest_posts(count, announcements=True)
