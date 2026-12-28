"""
Constants of the WebsearchPlugin manifest.

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.WEBSEARCH_PLUGIN.value
"""The manifest's ``kind``: ``WebsearchPlugin``."""

MAX_QUERY_LENGTH = 400
"""The maximum length of a search query, in characters."""
MAX_URL_LENGTH = 2048
"""The maximum length of a URL to fetch, in characters."""
MAX_RESULTS = 20
"""The maximum number of search results that a plugin can return."""
DEFAULT_MAX_RESULTS = 5
"""The number of results that a search returns, unless the manifest says otherwise."""

MIN_FETCH_CHARACTERS = 1000
"""The lowest limit of a web page's characters that a manifest can set."""

MAX_FETCH_CHARACTERS = 100_000
"""The maximum number of characters of a web page that a plugin can return."""
DEFAULT_FETCH_CHARACTERS = 20_000
"""How many characters of a web page are returned, unless the manifest says otherwise."""

MAX_TIMEOUT = 60
"""The longest ``timeout`` that a manifest can give, in seconds."""

DEFAULT_TIMEOUT = 15
"""How long a request may take, in seconds, unless the manifest says otherwise."""

MAX_CACHE_TTL = 86_400
"""The longest ``cacheTtl`` that a manifest can give, in seconds: a day."""

MAX_DOMAINS = 100
"""The maximum number of domains in an allow list or a block list."""
