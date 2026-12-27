"""
The constants of the llmtool app.

They are its names, the names of its api key Secrets, and how long the results of its plugins are cached.
"""

import os
from enum import IntEnum

from django.utils.translation import gettext_noop

namespace = "llmtool"
"""The app's Django label, and the namespace of its urls."""

presentation_app_name = gettext_noop("LLMTool")
"""The app's name, as the web console shows it."""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The app's directory."""

DATA_PATH = HERE
"""The app's directory of data files, which is the app's own directory."""

LLMTOOL_ENV_PREFIX = "APP_LLMTOOL_"
"""
The prefix of the llmtool app's environment variables, after the optional ``SMARTER_``.

E.g. ``SMARTER_APP_LLMTOOL_TAVILY_API_KEY``. ``manage.py initialize_llmtool_api_keys`` stores each key as
a Secret named without it, e.g. ``tavily_api_key``, which the plugins' manifests name.
"""

TAVILY_API_KEY_SECRET_NAME = "tavily_api_key"
"""The Secret of the Tavily web search api key, which WebsearchPlugins such as smarter_project_websearch use."""

BRAVE_SEARCH_API_KEY_SECRET_NAME = "brave_search_api_key"
"""
The Secret of the Brave Search api key.

ImageSearchPlugins such as safe_image_search use it, and so do the Brave WebsearchPlugin samples
such as research_assistant.
"""

ONE_MINUTE = 60
"""A minute, in seconds."""

ONE_HOUR = 60 * ONE_MINUTE
"""An hour, in seconds."""

ONE_DAY = 24 * ONE_HOUR
"""A day, in seconds."""

ONE_WEEK = 7 * ONE_DAY
"""A week, in seconds."""


class PluginCacheTtl(IntEnum):
    """
    Seconds to cache the results of each kind of plugin's remote calls, with ``@cache_results``.

    Each TTL reflects how quickly the remote data is expected to change. The ImageSearch and
    Websearch values are the defaults of the manifest's ``cacheTtl``, which a plugin may override.
    """

    DEFAULT = ONE_HOUR
    """The default TTL for a plugin's remote calls to safe_http.py, if the plugin does not specify a cacheTtl in its manifest."""

    API = ONE_HOUR
    """An ApiPlugin's GET responses.

    Other methods may change something, so they are never cached.
    """

    SQL = ONE_HOUR
    """A SqlPlugin's query results."""

    SKILL = 3 * ONE_DAY
    """A SkillPlugin's remote skill, retrieved from GitHub or another https host."""

    IMAGE_SEARCH = ONE_WEEK
    """An ImageSearchPlugin's Brave Image Search API responses."""

    FILE_LIBRARY = ONE_HOUR
    """A FileLibraryPlugin's listing of the files in an operator's storage."""

    FILE_LIBRARY_MAX = ONE_DAY
    """The longest that a FileLibraryPlugin may cache its listing: a file added to the storage shows within a day."""

    WEBSEARCH = ONE_HOUR
    """A WebsearchPlugin's search results and web pages."""

    WEBSEARCH_ROBOTS_TXT = ONE_HOUR
    """The robots.txt files that a WebsearchPlugin obeys."""


OFFICIAL_EXTENSIONS = ("calculator", "date-calculator", "weather")
"""The slugs of the official Smarter Extensions, which ``manage.py install_official_extensions`` installs from the registry."""

TASK_NAME_PREFIX = "smarter.apps.llmtool.tasks"
"""
The start of every llmtool task's Celery name, e.g. ``smarter.apps.llmtool.tasks.run_tool_call``.

The tasks were one module, ``tasks.py``, and are now a package. Each task names itself with this prefix and its
function's name, whatever its module, because Celery Beat's schedule, the tool worker's registry
(:func:`smarter.lib.celery_conf.tool_worker_tasks`) and any message already waiting in Redis use those names.
"""
