"""
Reads a website's robots.txt, and says whether Smarter may read a page.

A manifest can turn the check off, with ``respectRobotsTxt``.
"""

from typing import Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.runner.http import fetch_with_runner
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import MAX_ROBOTS_BYTES, USER_AGENT, USER_AGENT_TOKEN

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


def robots_rules(url: str, timeout: float) -> Optional[RobotFileParser]:
    """
    Return the robots.txt rules of a URL's website, or None if the website may not be read.

    Per RFC 9309, a missing robots.txt (4xx) permits everything, and an unreachable robots.txt
    (5xx, or a network error) permits nothing. robots.txt files are cached for an hour.

    :param url: The URL.
    :param timeout: How long the request may take, in seconds.
    :returns: The rules, or None.
    """
    parsed = urlparse(url)

    @cache_results(timeout=PluginCacheTtl.WEBSEARCH_ROBOTS_TXT)
    def get_cached_robots_txt(netloc: str) -> str:
        """
        Request a website's robots.txt.

        The text is cached.

        :param netloc: The website's host, with its port if it has one.
        :returns: The text, or an empty string if the website has no robots.txt.
        :raises SafeHttpError: If robots.txt is unreachable, which isn't cached.
        """
        try:
            # through the tool runner: the website is one that the LLM chose.
            response = fetch_with_runner(
                f"https://{netloc}/robots.txt",
                headers={"User-Agent": USER_AGENT},
                timeout=timeout,
                max_bytes=MAX_ROBOTS_BYTES,
            )
        except safe_http.SafeHttpError as e:
            if e.status_code and 400 <= e.status_code < 500:
                return ""
            # raise rather than return so that an unreachable robots.txt is never cached.
            raise
        return response.content.decode("utf-8", errors="replace")

    try:
        text = get_cached_robots_txt(parsed.netloc.lower())
    except safe_http.SafeHttpError as e:
        logger.info("robots.txt of %s is unreachable: %s", parsed.netloc, e)
        return None
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    return parser


def robots_permit(url: str, timeout: float) -> bool:
    """
    Return True if a website's robots.txt permits the Smarter user agent to read a URL.

    :param url: The URL to read.
    :param timeout: Seconds to wait for robots.txt.
    :returns: True if robots.txt permits it. A missing robots.txt permits everything, and an
        unreachable one permits nothing.
    """
    rules = robots_rules(url, timeout)
    return rules is not None and rules.can_fetch(USER_AGENT_TOKEN, url)
