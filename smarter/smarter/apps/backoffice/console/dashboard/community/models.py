"""
The responses of the dashboard's community widgets: Latest Blog Posts, Latest Releases and Latest Runtime Activity.

The dashboard's React app, ``@smarter/dashboard``, reads them. Their fields are camelCase.
"""

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType


class CommunityApiModel(BaseModel):
    """The base class of the community widgets' models: camelCase JSON, and no undeclared fields."""

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    def to_json(self) -> SmarterDictType:
        """
        Return the model as the api returns it.

        :returns: The fields that JSON can hold, with camelCase names.
        """
        return self.model_dump(mode="json")


class BlogPost(CommunityApiModel):
    """
    A post of the project's blog, as the Latest Blog Posts and Latest Releases widgets list it.

    The title and the excerpt are plain text, so the widgets never render the blog's HTML.
    """

    title: str = Field(description="The post's title, as plain text.")
    url: str = Field(description="The post's permalink.")
    published_at: str = Field(description="When the post was published, in ISO 8601, UTC, e.g. 2026-12-01T15:04:05Z.")
    excerpt: str = Field(description="The beginning of the post, as plain text, at most a few sentences.")


class BlogPostsResponse(CommunityApiModel):
    """The response of ``POST /api/web/console/blog-posts/`` and ``POST /api/web/console/announcements/``."""

    posts: list[BlogPost] = Field(description="The newest first. Empty when the blog can't be read.")
    blog_url: str = Field(description="The blog's url, for a link to the rest of its posts.")


class SlackActivityMessage(CommunityApiModel):
    """
    A message of the project's Slack channel, as the Latest Runtime Activity widget lists it.

    It doesn't name its sender: every user of the platform sees the widget.
    """

    text: str = Field(description="The message's first line, as plain text, without Slack's markup.")
    posted_at: str = Field(description="When it was posted, in ISO 8601, UTC, e.g. 2026-12-01T15:04:05Z.")
    url: str = Field(description="The message's permalink in Slack.")


class SlackActivityResponse(CommunityApiModel):
    """
    The response of ``POST /api/web/console/slack-activity/``.

    The messages are those that the worker last read from Slack. The request itself never calls Slack.
    """

    messages: list[SlackActivityMessage] = Field(
        description="The newest first. Empty when no channel is configured, or the worker hasn't read it yet."
    )
    channel: str = Field(description="The channel's name, without its #, e.g. smarter, or empty when it is set by id.")
    slack_url: str = Field(description="The invite link of the Slack workspace, or empty.")
