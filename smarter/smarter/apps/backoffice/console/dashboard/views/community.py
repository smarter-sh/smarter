# pylint: disable=W0613
"""
API views for the dashboard's news of The Smarter Project: Latest Blog Posts, Latest Releases and Latest Runtime Activity.

Every user sees the same news, read by :mod:`smarter.apps.backoffice.console.dashboard.community`. A widget whose
source isn't configured, or failed, gets an empty list, and hides itself.

- :class:`BlogPostsView`: the blog's newest posts that aren't announcements, a
  :class:`~smarter.apps.backoffice.console.dashboard.community.models.BlogPostsResponse`.
- :class:`BlogAnnouncementsView`: the blog's newest announcements, a
  :class:`~smarter.apps.backoffice.console.dashboard.community.models.BlogPostsResponse`.
- :class:`SlackActivityView`: the Slack channel's newest messages, which the worker cached, a
  :class:`~smarter.apps.backoffice.console.dashboard.community.models.SlackActivityResponse`.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse

from smarter.apps.backoffice.console.dashboard.community.blog import (
    latest_announcements,
    latest_blog_posts,
)
from smarter.apps.backoffice.console.dashboard.community.models import (
    BlogPostsResponse,
    SlackActivityResponse,
)
from smarter.apps.backoffice.console.dashboard.community.slack import (
    activity_channel_name,
    latest_slack_activity,
)
from smarter.apps.backoffice.console.dashboard.const import COMMUNITY_ITEMS
from smarter.apps.backoffice.mcpserver.services.repositories import project_blog
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.common.conf import smarter_settings
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class BlogPostsView(SmarterAuthenticatedWebView):
    """
    API view for the dashboard's Latest Blog Posts widget.

    A ``POST`` returns the blog's newest posts that aren't announcements, at most
    :data:`~smarter.apps.backoffice.console.const.COMMUNITY_ITEMS`, the newest first.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Handle POST requests to return the blog's newest posts.

        :param request: The incoming HTTP POST request. Its body is ignored.
        :type request: django.http.HttpRequest
        :returns: A :class:`~smarter.apps.backoffice.console.dashboard.community.models.BlogPostsResponse`.
        :rtype: django.http.JsonResponse
        """
        posts = latest_blog_posts(COMMUNITY_ITEMS)
        logger.debug("%s blog posts.", len(posts))
        response = BlogPostsResponse(posts=posts, blog_url=project_blog().url)
        return JsonResponse(response.to_json(), status=HTTPStatus.OK)


class BlogAnnouncementsView(SmarterAuthenticatedWebView):
    """
    API view for the dashboard's Latest Releases widget.

    A ``POST`` returns the blog's newest announcements, at most
    :data:`~smarter.apps.backoffice.console.const.COMMUNITY_ITEMS`, the newest first.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Handle POST requests to return the blog's newest announcements.

        :param request: The incoming HTTP POST request. Its body is ignored.
        :type request: django.http.HttpRequest
        :returns: A :class:`~smarter.apps.backoffice.console.dashboard.community.models.BlogPostsResponse`.
        :rtype: django.http.JsonResponse
        """
        posts = latest_announcements(COMMUNITY_ITEMS)
        logger.debug("%s blog announcements.", len(posts))
        response = BlogPostsResponse(posts=posts, blog_url=project_blog().url)
        return JsonResponse(response.to_json(), status=HTTPStatus.OK)


class SlackActivityView(SmarterAuthenticatedWebView):
    """
    API view for the dashboard's Latest Runtime Activity widget.

    A ``POST`` returns the newest messages of the Slack channel
    ``smarter_settings.subsystem_slack_activity_channel``, at most
    :data:`~smarter.apps.backoffice.console.const.COMMUNITY_ITEMS`, the newest first, as the worker cached them.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Handle POST requests to return the Slack channel's newest messages.

        :param request: The incoming HTTP POST request. Its body is ignored.
        :type request: django.http.HttpRequest
        :returns: A :class:`~smarter.apps.backoffice.console.dashboard.community.models.SlackActivityResponse`.
        :rtype: django.http.JsonResponse
        """
        messages = latest_slack_activity(COMMUNITY_ITEMS)
        logger.debug("%s Slack messages.", len(messages))
        slack_url = ""
        if smarter_settings.platform_branding_url_slack:
            slack_url = str(smarter_settings.platform_branding_url_slack)
        response = SlackActivityResponse(
            messages=messages,
            channel=activity_channel_name(),
            slack_url=slack_url,
        )
        return JsonResponse(response.to_json(), status=HTTPStatus.OK)
