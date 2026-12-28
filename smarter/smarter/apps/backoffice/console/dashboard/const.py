"""
Provides the constants of the dashboard page, ``/dashboard/``.

They are its url namespace, and the limits of its community widgets, which show posts of the project's blog and messages
of its Slack channel. Both are other services, which can be slow or refuse frequent requests, so most of these constants
say how long to cache what they return, and how long to wait for it.
"""

from smarter.common.const import VERSION

namespace = "dashboard"
"""The url namespace of the dashboard page and the console pages beside it, at ``/dashboard/``."""

COMMUNITY_ITEMS = 4
"""
The number of posts or messages that each of the dashboard's community widgets shows.

The widgets are Latest Blog Posts, Latest Releases and Latest Runtime Activity.
"""

COMMUNITY_USER_AGENT = f"Smarter/{VERSION.get('__version__', '0.0.0')} Dashboard (+https://smarter.sh)"
"""The User-Agent of the dashboard's requests to the blog's WordPress REST api."""

BLOG_ANNOUNCEMENTS_CATEGORY = "announcements"
"""The slug of the blog's category of announcements, which Latest Releases shows and Latest Blog Posts leaves out."""

BLOG_POSTS_CACHE_TIMEOUT = 60 * 60
"""Seconds that the blog's newest posts are cached: an hour."""

BLOG_CATEGORY_CACHE_TIMEOUT = 24 * 60 * 60
"""Seconds that the id of the blog's announcements category is cached: a day."""

BLOG_REQUEST_TIMEOUT = 10
"""Seconds to wait for the blog's WordPress REST api, while a user waits for the dashboard."""

BLOG_EXCERPT_LENGTH = 200
"""The most characters of a post's excerpt that the dashboard shows."""

SLACK_ACTIVITY_CACHE_TIMEOUT = 15 * 60
"""
Seconds that the Slack channel's newest messages are cached: 15 minutes.

That is longer than :data:`SLACK_ACTIVITY_REFRESH_INTERVAL`, since
:func:`~smarter.apps.backoffice.console.tasks.community.refresh_slack_activity` replaces them at each refresh. They
expire only when the worker or Celery Beat stops, so that Latest Runtime Activity never shows messages that are hours
old.
"""

SLACK_ACTIVITY_REFRESH_INTERVAL = 5 * 60
"""Seconds between two refreshes of the Slack channel's newest messages: five minutes.

Celery Beat's schedule uses it: one ``conversations.history`` request every five minutes, well within Slack's rate
limits.
"""

SLACK_CHANNEL_ID_CACHE_TIMEOUT = 24 * 60 * 60
"""Seconds that the id of the Slack channel, found by its name, is cached: a day."""

SLACK_ACTIVITY_TEXT_LENGTH = 200
"""The most characters of a Slack message that Latest Runtime Activity shows."""
