"""
Test the dashboard's news of The Smarter Project: :mod:`smarter.apps.backoffice.dashboard.community`, its task, and its api views.

Nothing reaches the blog or Slack. The blog's responses are real ones, saved from its public WordPress REST api in
``tests/data/community/``, and ``requests.get`` returns them. Slack is the in-memory Slack service.
"""

from contextlib import ExitStack, contextmanager
from http import HTTPStatus
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.dashboard.community import blog, slack
from smarter.apps.backoffice.dashboard.community.blog import (
    BLOG_EXCERPT_LENGTH,
    blog_category_id,
    blog_posts,
    latest_announcements,
    latest_blog_posts,
    plain_text,
    shortened,
)
from smarter.apps.backoffice.dashboard.community.slack import (
    activity_channel_name,
    latest_slack_activity,
    posted_at,
    refresh_slack_activity,
    slack_activity,
    slack_channel_id,
)
from smarter.apps.backoffice.dashboard.tasks.community import (
    refresh_slack_activity as refresh_slack_activity_task,
)
from smarter.apps.backoffice.dashboard.views.views.api.urls import (
    DashboardApiReverseNames,
)
from smarter.apps.backoffice.mcpserver.services.repositories import project_blog
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.infrastructure.services import (
    InMemorySlackService,
    configure_slack,
)
from smarter.apps.core.infrastructure.services.slack import SlackHistoryMessage
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase

DATA = Path(__file__).parent / "data" / "community"
BLOG_MODULE = "smarter.apps.backoffice.dashboard.community.blog"
SLACK_MODULE = "smarter.apps.backoffice.dashboard.community.slack"
ANNOUNCEMENTS_ID = 4
"""The id of the announcements category, in the saved categories response."""

SETTINGS_READERS = (SLACK_MODULE, "smarter.apps.backoffice.dashboard.views.views.api.community")
"""The modules that read the settings that these tests change."""


@contextmanager
def settings_with(**update):
    """
    Use a copy of smarter_settings with these fields changed, where the community's code reads it.

    The settings are frozen, so a field can't be patched: each module gets the copy instead.
    """
    settings = smarter_settings.model_copy(update=update)
    with ExitStack() as stack:
        for module in SETTINGS_READERS:
            stack.enter_context(patch(f"{module}.smarter_settings", settings))
        yield settings


def saved(name: str) -> object:
    """A saved response of the blog's WordPress REST api."""
    with open(DATA / name, encoding="utf-8") as file:
        return json.load(file)


def wordpress_response(body=None, status_code: int = 200) -> MagicMock:
    """A fake requests.Response, whose json() is ``body``, or raises it if it is an exception."""
    fake = MagicMock(status_code=status_code)
    if isinstance(body, Exception):
        fake.json.side_effect = body
    else:
        fake.json.return_value = body
    return fake


class FakeWordPress:
    """``requests.get`` of the blog: its saved categories and posts, by the url requested."""

    def __init__(self, categories=None, posts=None):
        self.categories = saved("wordpress_categories.json") if categories is None else categories
        self.posts = saved("wordpress_posts.json") if posts is None else posts
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, params: dict[str, str], headers: dict[str, str], timeout: int) -> MagicMock:
        self.calls.append((url, params))
        if url.endswith("/categories"):
            return wordpress_response(self.categories)
        return wordpress_response(self.posts)

    def posts_params(self) -> list[dict[str, str]]:
        """The query of each request for posts."""
        found = []
        for url, params in self.calls:
            if url.endswith("/posts"):
                found.append(params)
        return found


class BlogTestBase(SmarterTestBase):
    """Each test starts with nothing cached, and requests.get faked."""

    def setUp(self):
        super().setUp()
        self.blog = project_blog()
        self.invalidate()
        self.addCleanup(self.invalidate)
        self.wordpress = FakeWordPress()
        get = patch(f"{BLOG_MODULE}.requests.get", side_effect=self.wordpress)
        self.get = get.start()
        self.addCleanup(get.stop)

    def invalidate(self):
        """Forget the cached category and posts."""
        blog_category_id.invalidate(self.blog.url, "announcements")
        for category_id in (ANNOUNCEMENTS_ID, None):
            for in_category in (True, False):
                blog_posts.invalidate(self.blog.posts_api_url, 4, category_id, in_category)


class TestBlogFeed(BlogTestBase):
    """Test latest_blog_posts() and latest_announcements()."""

    def test_latest_blog_posts(self):
        """The newest posts outside the announcements category, as plain text."""
        posts = latest_blog_posts(4)
        self.assertEqual(len(posts), 4)
        expected = saved("wordpress_posts.json")
        assert isinstance(expected, list)
        first = posts[0]
        self.assertEqual(first.url, expected[0]["link"])
        self.assertEqual(first.title, plain_text(expected[0]["title"]["rendered"]))
        self.assertTrue(first.published_at.startswith(expected[0]["date_gmt"]))
        self.assertTrue(first.published_at.endswith("Z"))
        for post in posts:
            self.assertNotIn("<", post.title)
            self.assertNotIn("<p>", post.excerpt)
            self.assertLessEqual(len(post.excerpt), BLOG_EXCERPT_LENGTH)
        self.assertEqual(self.wordpress.posts_params()[0]["categories_exclude"], str(ANNOUNCEMENTS_ID))
        self.assertNotIn("categories", self.wordpress.posts_params()[0])
        url, params = self.wordpress.calls[0]
        self.assertEqual(url, f"{self.blog.url}/wp-json/wp/v2/categories")
        self.assertEqual(params, {"slug": "announcements", "_fields": "id"})

    def test_latest_announcements(self):
        """The newest posts of the announcements category."""
        posts = latest_announcements(4)
        self.assertEqual(len(posts), 4)
        params = self.wordpress.posts_params()[0]
        self.assertEqual(params["categories"], str(ANNOUNCEMENTS_ID))
        self.assertNotIn("categories_exclude", params)
        self.assertEqual(params["per_page"], "4")
        self.assertEqual(params["_fields"], "id,date_gmt,link,title,excerpt")

    def test_cached(self):
        """The blog is asked once: the category's id and the posts are cached."""
        latest_blog_posts(4)
        latest_blog_posts(4)
        latest_announcements(4)
        self.assertEqual(len(self.wordpress.calls), 3, "the category once, and each list of posts once")

    def test_no_announcements_category(self):
        """A blog without the category: every post is a blog post, and there are no announcements."""
        self.wordpress.categories = []
        self.assertEqual(latest_announcements(4), [])
        self.assertEqual(len(latest_blog_posts(4)), 4)
        params = self.wordpress.posts_params()
        self.assertEqual(len(params), 1, "announcements are not requested")
        self.assertNotIn("categories_exclude", params[0])

    def test_failures_are_not_cached(self):
        """A failure is logged, and the widget gets nothing; the next request asks the blog again."""
        for side_effect, error in (
            (requests.exceptions.ConnectionError("down"), "could not be reached: ConnectionError"),
            (wordpress_response({"code": "rest_forbidden"}, status_code=403), "answered HTTP 403"),
            (wordpress_response(ValueError("not json")), "did not answer JSON"),
            (wordpress_response({"not": "a list"}), "did not answer a list of categories"),
        ):
            with self.subTest(error=error):
                self.invalidate()
                self.get.side_effect = [side_effect]
                with patch(f"{BLOG_MODULE}.logger") as logger:
                    self.assertEqual(latest_blog_posts(4), [])
                self.assertIn(error, str(logger.warning.call_args))
        self.get.side_effect = self.wordpress
        self.assertEqual(len(latest_blog_posts(4)), 4)

    def test_posts_that_are_not_posts(self):
        self.wordpress.posts = [{"id": "not an id"}]
        with patch(f"{BLOG_MODULE}.logger") as logger:
            self.assertEqual(latest_blog_posts(4), [])
        self.assertIn("did not answer a list of posts", str(logger.warning.call_args))

    def test_user_agent_and_timeout(self):
        latest_blog_posts(4)
        call = self.get.call_args
        self.assertTrue(call.kwargs["headers"]["User-Agent"].startswith("Smarter/"))
        self.assertEqual(call.kwargs["timeout"], blog.BLOG_REQUEST_TIMEOUT)


class TestBlogText(SmarterTestBase):
    """Test plain_text() and shortened()."""

    def test_plain_text(self):
        self.assertEqual(plain_text("<p>Smarter&#8217;s  new\n release&hellip;</p>"), "Smarter’s new release…")
        self.assertEqual(plain_text("Tom &amp; Jerry"), "Tom & Jerry")
        self.assertEqual(plain_text(""), "")

    def test_shortened(self):
        self.assertEqual(shortened("short", 10), "short")
        self.assertEqual(shortened("one two three four", 12), "one two…")
        self.assertEqual(shortened("one, two three", 9), "one…")
        self.assertEqual(shortened("abcdefghijkl", 6), "abcde…")


class SlackTestBase(SmarterTestBase):
    """Each test starts with nothing cached, the in-memory Slack service, and the channel ``smarter``."""

    def setUp(self):
        super().setUp()
        self.slack = InMemorySlackService()
        configure_slack(lambda: self.slack)
        self.addCleanup(configure_slack, None)
        self.invalidate()
        self.addCleanup(self.invalidate)
        self.enterContext(settings_with(subsystem_slack_activity_channel="smarter"))

    def invalidate(self):
        """Forget the cached channel id and messages."""
        slack_channel_id.invalidate("smarter")
        slack_activity.invalidate("smarter", 4)

    def post(self, *texts: str) -> None:
        """Post messages to #smarter, the oldest first."""
        for text in texts:
            self.slack.post_message("smarter", text)


class TestSlackActivity(SlackTestBase):
    """Test refresh_slack_activity(), in the worker, and latest_slack_activity(), in the app."""

    def test_refresh_then_read(self):
        """The worker caches the newest messages, as plain text with their permalinks, and the app reads them."""
        self.post("first", ":x: *Tests failed*", ":white_check_mark: *Deployed* <https://example.com/run|v1.2.3>")
        self.assertEqual(refresh_slack_activity(4), 3)
        messages = latest_slack_activity(4)
        self.assertEqual([m.text for m in messages], ["✅ Deployed v1.2.3", "❌ Tests failed", "first"])
        self.assertEqual(messages[0].url, "https://example.slack.com/archives/CSMARTER/p1700000000000003")
        self.assertEqual(messages[0].posted_at, "2023-11-14T22:13:20Z")

    def test_the_app_holds_no_token(self):
        """The app's Slack service isn't ready: it reads only what the worker cached, and asks Slack nothing."""
        app_slack = InMemorySlackService(ready=False)
        configure_slack(lambda: app_slack)
        with patch(f"{SLACK_MODULE}.logger") as logger:
            self.assertEqual(latest_slack_activity(4), [])
        self.assertIn("not cached", str(logger.debug.call_args))
        self.post("hello")
        configure_slack(lambda: self.slack)
        refresh_slack_activity(4)
        configure_slack(lambda: app_slack)
        self.assertEqual([m.text for m in latest_slack_activity(4)], ["hello"])

    def test_refresh_replaces_the_cached_messages(self):
        self.post("first")
        refresh_slack_activity(4)
        self.post("second")
        self.assertEqual([m.text for m in latest_slack_activity(4)], ["first"], "cached")
        refresh_slack_activity(4)
        self.assertEqual([m.text for m in latest_slack_activity(4)], ["second", "first"])

    def test_at_most_count(self):
        self.post("1", "2", "3", "4", "5", "6")
        self.assertEqual(refresh_slack_activity(4), 4)
        self.assertEqual([m.text for m in latest_slack_activity(4)], ["6", "5", "4", "3"])

    def test_changes_to_the_channel_are_left_out(self):
        """Joins, topics and empty messages aren't shown."""
        history = [
            SlackHistoryMessage(ts="1700000005.000000", text="<@U0123> has joined the channel", subtype="channel_join"),
            SlackHistoryMessage(ts="1700000004.000000", text="set the topic", subtype="channel_topic"),
            SlackHistoryMessage(ts="1700000003.000000", text=":unknown_emoji:"),
            SlackHistoryMessage(ts="1700000002.000000", text="*Released* v2", subtype="bot_message"),
        ]
        self.post("so that #smarter exists")
        with patch.object(self.slack, "channel_history", return_value=history) as channel_history:
            self.assertEqual(refresh_slack_activity(4), 1)
        channel_history.assert_called_once_with("CSMARTER", 12)
        self.assertEqual([m.text for m in latest_slack_activity(4)], ["Released v2"])

    def test_no_channel(self):
        with settings_with(subsystem_slack_activity_channel=None):
            self.assertEqual(refresh_slack_activity(4), 0)
            self.assertEqual(latest_slack_activity(4), [])
            self.assertEqual(activity_channel_name(), "")

    def test_channel_name(self):
        self.assertEqual(activity_channel_name(), "smarter")
        with settings_with(subsystem_slack_activity_channel="C0123456789"):
            self.assertEqual(activity_channel_name(), "", "an id is not shown")


class TestRefreshSlackActivityTask(SlackTestBase):
    """Test the Celery task that Celery Beat sends to the worker."""

    def test_task(self):
        self.post("hello")
        self.assertEqual(refresh_slack_activity_task(), 1)
        self.assertEqual(refresh_slack_activity_task.name, "smarter.apps.dashboard.tasks.refresh_slack_activity")

    def test_failure_is_logged(self):
        """A bot without the scope: the task logs a warning, without raising, and the widget hides."""
        self.slack.errors["conversations.list"] = "missing_scope"
        with patch("smarter.apps.backoffice.dashboard.tasks.community.logger") as logger:
            self.assertEqual(refresh_slack_activity_task(), 0)
        self.assertIn("conversations.list failed: missing_scope", str(logger.warning.call_args))
        self.assertEqual(latest_slack_activity(4), [])


class TestSlackText(SmarterTestBase):
    """Test slack.plain_text() and posted_at()."""

    def test_plain_text(self):
        cases = {
            ":white_check_mark: *Deployed* to prod\n```\nlog\n```": "✅ Deployed to prod",
            "\n\n:rocket: _Released_ `v1.0`": "🚀 _Released_ v1.0",
            "See <https://example.com/a|the run> and <https://example.com/b>": "See the run and https://example.com/b",
            "Hi <@U0123456789>, see <#C0123456789|general> <!here>": "Hi , see #general @here",
            "a &amp; b &lt;c&gt; :some_custom_emoji: ~gone~": "a & b <c> gone",
            "```only code```": "",
            "email_job_log finished": "email_job_log finished",
        }
        for mrkdwn, expected in cases.items():
            with self.subTest(mrkdwn=mrkdwn):
                self.assertEqual(slack.plain_text(mrkdwn), expected)

    def test_plain_text_is_shortened(self):
        text = slack.plain_text("word " * 100)
        self.assertLessEqual(len(text), slack.SLACK_ACTIVITY_TEXT_LENGTH)
        self.assertTrue(text.endswith("…"))

    def test_posted_at(self):
        self.assertEqual(posted_at("1700000000.000100"), "2023-11-14T22:13:20Z")


class TestCommunityApiViews(TestAccountMixin):
    """Test the api views of Latest Blog Posts, Latest Releases and Latest Runtime Activity."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.addCleanup(self.client.logout)
        self.client.force_login(self.non_admin_user)
        self.blog = project_blog()
        self.wordpress = FakeWordPress()
        get = patch(f"{BLOG_MODULE}.requests.get", side_effect=self.wordpress)
        get.start()
        self.addCleanup(get.stop)
        self.slack = InMemorySlackService()
        configure_slack(lambda: self.slack)
        self.addCleanup(configure_slack, None)
        self.enterContext(settings_with(subsystem_slack_activity_channel="smarter"))
        self.invalidate()
        self.addCleanup(self.invalidate)

    def invalidate(self):
        blog_category_id.invalidate(self.blog.url, "announcements")
        for in_category in (True, False):
            blog_posts.invalidate(self.blog.posts_api_url, 4, ANNOUNCEMENTS_ID, in_category)
        slack_channel_id.invalidate("smarter")
        slack_activity.invalidate("smarter", 4)

    def url(self, name: str) -> str:
        return reverse(f"{DashboardApiReverseNames.namespace}:{name}")

    def test_blog_posts(self):
        response = self.client.post(
            self.url(DashboardApiReverseNames.blog_posts), "{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        body = response.json()
        self.assertEqual(body["blogUrl"], self.blog.url)
        self.assertEqual(len(body["posts"]), 4)
        self.assertEqual(set(body["posts"][0]), {"title", "url", "publishedAt", "excerpt"})
        self.assertIn("categories_exclude", self.wordpress.posts_params()[0])

    def test_announcements(self):
        response = self.client.post(
            self.url(DashboardApiReverseNames.blog_announcements), "{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(len(response.json()["posts"]), 4)
        self.assertIn("categories", self.wordpress.posts_params()[0])

    def test_slack_activity(self):
        self.slack.post_message("smarter", ":white_check_mark: *Deployed*")
        refresh_slack_activity(4)
        response = self.client.post(
            self.url(DashboardApiReverseNames.slack_activity), "{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        body = response.json()
        self.assertEqual(body["channel"], "smarter")
        self.assertEqual(body["slackUrl"], str(smarter_settings.platform_branding_url_slack or ""))
        self.assertEqual(body["messages"][0]["text"], "✅ Deployed")
        self.assertEqual(set(body["messages"][0]), {"text", "postedAt", "url"})

    def test_slack_activity_without_branding_link(self):
        with settings_with(subsystem_slack_activity_channel="smarter", platform_branding_url_slack=None):
            response = self.client.post(
                self.url(DashboardApiReverseNames.slack_activity), "{}", content_type="application/json"
            )
        self.assertEqual(response.json(), {"messages": [], "channel": "smarter", "slackUrl": ""})

    def test_anonymous(self):
        self.client.logout()
        for name in (
            DashboardApiReverseNames.blog_posts,
            DashboardApiReverseNames.blog_announcements,
            DashboardApiReverseNames.slack_activity,
        ):
            with self.subTest(name=name):
                response = self.client.post(self.url(name), "{}", content_type="application/json")
                self.assertEqual(response.status_code, HTTPStatus.FOUND)
