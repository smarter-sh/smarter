"""
Provides :class:`WebFetchToolCall`, the reading of a page as a call that the tool worker executes.

The call has the domain policy with it, so that the tool worker checks every redirect.
"""

from typing import Callable, Final, Literal

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
    url_host,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.runner import ToolCall, ToolCallResult
from smarter.apps.backoffice.llmtool.runner.http import response_to_value

from .const import ACCEPT, MAX_PAGE_BYTES, MAX_REDIRECTS, USER_AGENT
from .robots import robots_permit

WEBFETCH_TOOL_CALL_KIND: Final = "webfetch"
"""The ``kind`` of a page fetch, which selects :func:`execute_webfetch_call`."""


class WebFetchToolCall(ToolCall):
    """
    The WebsearchPlugin's fetch of a page, resolved for execution.

    ``safe_http.fetch``'s ``redirect_policy`` is a function, which can't travel with a call, so the
    call carries what it decides on instead, and :func:`execute_webfetch_call` builds the function
    where the call runs, with :func:`make_redirect_policy`.

    :ivar url: The page's url, normalized.
    :ivar allowed: The domain policy's allowed domains, which each redirect must satisfy.
    :ivar blocked: The domain policy's blocked domains.
    :ivar respect_robots_txt: Whether each redirect must also be permitted by its website's robots.txt.
    :ivar timeout: Seconds to wait for each request.
    """

    kind: Literal["webfetch"] = WEBFETCH_TOOL_CALL_KIND
    url: str
    allowed: tuple[str, ...] = Field(default_factory=tuple)
    blocked: tuple[str, ...] = Field(default_factory=tuple)
    respect_robots_txt: bool = True
    timeout: float = safe_http.DEFAULT_TIMEOUT


def make_redirect_policy(policy: DomainPolicy, respect_robots_txt: bool, timeout: float) -> Callable[[str], None]:
    """
    Return a safe_http redirect policy that enforces the domain policy and robots.txt on each redirect.

    :param policy: The domain policy that each redirect's URL must satisfy.
    :param respect_robots_txt: Whether each redirect's URL must also be permitted by its website's robots.txt.
    :param timeout: Seconds to wait for robots.txt.
    :returns: A function that takes a redirect's URL, and raises ``SafeHttpError`` if it is not permitted.
    """

    def redirect_policy(url: str) -> None:
        """
        Check that a redirect may be followed.

        :param url: The URL to which the page redirects.
        :raises SafeHttpError: If the domain policy or the website's robots.txt doesn't permit it.
        """
        if not policy.permits_url(url):
            raise safe_http.SafeHttpError(f"the page redirected to {url_host(url)}, which is not permitted.")
        if respect_robots_txt and not robots_permit(url, timeout):
            raise safe_http.SafeHttpError(f"the page redirected to {url}, which robots.txt does not permit reading.")

    return redirect_policy


def execute_webfetch_call(call: ToolCall) -> ToolCallResult:
    """
    Execute a resolved page fetch, enforcing the domain policy and robots.txt on each redirect.

    :param call: The call, a :class:`WebFetchToolCall`.
    :returns: The response, as :func:`~smarter.apps.backoffice.llmtool.runner.http.response_to_value` returns
        it, with its status code; or a result with a ``failure``, with the status code if the
        server answered.
    :raises TypeError: If the call isn't a :class:`WebFetchToolCall`.
    """
    if not isinstance(call, WebFetchToolCall):
        raise TypeError(f"execute_webfetch_call() needs a WebFetchToolCall, not a {type(call).__name__}.")
    policy = DomainPolicy(allowed=call.allowed, blocked=call.blocked)
    redirect_policy = make_redirect_policy(policy, call.respect_robots_txt, call.timeout)
    try:
        response = safe_http.fetch(
            call.url,
            headers={"User-Agent": USER_AGENT, "Accept": ACCEPT},
            timeout=call.timeout,
            max_bytes=MAX_PAGE_BYTES,
            max_redirects=MAX_REDIRECTS,
            redirect_policy=redirect_policy,
        )
    except safe_http.SafeHttpError as e:
        return ToolCallResult(failure=str(e), status_code=e.status_code)
    result = ToolCallResult(value=response_to_value(response), status_code=response.status_code)
    return result
