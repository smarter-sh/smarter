"""
The limits, the timeout and the user agent of a skill's retrieval.

They bound what a skill's url can make Smarter download and store.
"""

from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.document import (
    MAX_RESOURCE_LENGTH,
)

GITHUB_API_URL = "https://api.github.com"
"""The address of GitHub's REST api."""


REQUEST_TIMEOUT = 15
"""Seconds to wait for each remote request."""


MAX_REDIRECTS = 3
"""How many redirects a request follows."""


MAX_RESPONSE_BYTES = 4 * MAX_RESOURCE_LENGTH
"""The maximum size of any single response, in bytes.

UTF-8 characters are at most 4 bytes.
"""


MAX_GITHUB_TREE_BYTES = 20_000_000
"""The maximum size of a GitHub git tree listing, in bytes."""


MAX_TOTAL_RESOURCE_BYTES = 10_000_000
"""The maximum combined size of a skill's bundled files, in bytes."""


USER_AGENT = "smarter-skill-plugin"
"""The ``User-Agent`` of each request."""
