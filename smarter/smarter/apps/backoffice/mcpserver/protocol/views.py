# pylint: disable=W0613
"""
The Django views of the MCPServer's two endpoints, over MCP's Streamable HTTP transport.

:class:`PublicEndpointView` is the endpoint of the public tools,
:class:`~smarter.apps.backoffice.mcpserver.protocol.public.PublicEndpoint`. It is mounted at:

- ``/api/v1/mcp/smarter-project/``: every repository of The Smarter Project.
- ``/api/v1/mcp/smarter-project/<repository>/``: one repository, e.g. ``smarter-cli``.

:class:`StaffEndpointView` is the endpoint of the staff-only tools,
:class:`~smarter.apps.backoffice.mcpserver.protocol.staff.StaffEndpoint`, at
``/api/v1/mcp/smarter-operations/``. It serves only the platform's staff
(:func:`~smarter.apps.core.account.utils.is_platform_staff`: the active staff users of the Smarter
account, not the admins of other accounts), in one of two ways:

- a request whose ``Authorization: Token`` header carries a staff user's api key (a
  ``SmarterAuthToken``), e.g. from Claude Code, or
- a request that this platform signed, whose ``X-Smarter-Acting-User`` header names the staff user
  who is chatting with an LLMClient, e.g. ``smarter_sysadmin``: see
  :mod:`~smarter.apps.backoffice.mcpserver.services.acting_user`. One that the platform signed for nobody in
  particular, e.g. the background refresh of an MCPClient's catalog, may list the tools, but every
  tool refuses to run.

Without a valid credential it answers ``401 Unauthorized``, and for a user who is not one of the
platform's staff ``403 Forbidden``, before it reads the request's JSON-RPC. The checks are in
:mod:`smarter.apps.backoffice.mcpserver.protocol.auth`.

Only POST is served. A POST whose messages are all notifications is answered ``202
Accepted``, with no body, and every other POST with ``application/json``. The server
issues no session, and offers no GET stream, so GET and DELETE are answered ``405 Method
Not Allowed``, which MCP clients expect of a stateless server.

The public endpoint requires no authentication: its read-only tools serve the public
repositories of The Smarter Project. A client may send the user's GitHub classic personal
access token in an ``Authorization: Bearer`` header, and is then also served the tools
that write as that user: ``create_issue``, ``comment_on_issue``, ``close_issue`` and
``create_pull_request``. The token is passed to the tool as a
``SecretStr``, and is never logged.

Both views count each request against a rate limit bucket, by api key, by the user that the
platform signed, or else by client address, with a lower limit for ``tools/call``, and answer
``429 Too Many Requests`` beyond it. Every response that a bucket counted carries the IETF
RateLimit header fields: see :mod:`smarter.apps.backoffice.mcpserver.protocol.ratelimit`.

.. note::

    **Experimental.** The MCPServer was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from http import HTTPStatus
from typing import Optional

import mcp_types
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from pydantic import JsonValue

from smarter.apps.backoffice.mcpserver.protocol.auth import (
    api_key,
    bearer_token,
    operations_address_allowed,
    staff_user,
    verified_staff_user,
)
from smarter.apps.backoffice.mcpserver.protocol.base import MCPEndpointBase
from smarter.apps.backoffice.mcpserver.protocol.public import PublicEndpoint
from smarter.apps.backoffice.mcpserver.protocol.ratelimit import (
    RATE_LIMITED,
    Bucket,
    RateLimitState,
    acting_user_bucket,
    address_bucket,
    consume,
    key_bucket,
    tool_calls_in,
)
from smarter.apps.backoffice.mcpserver.protocol.staff import StaffEndpoint
from smarter.apps.backoffice.mcpserver.services.acting_user import (
    ACTING_USER_HEADER,
    verify_acting_user,
)
from smarter.apps.backoffice.mcpserver.services.repositories import (
    get_repository,
    repository_names,
)
from smarter.lib import json, logging
from smarter.lib.django.views import SmarterView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPSERVER_LOGGING])

UNAUTHORIZED = -32001
"""The JSON-RPC error code of a request without a valid staff api key."""


def with_rate_limit_headers(response: HttpResponse, state: RateLimitState) -> HttpResponse:
    """
    Add a bucket's IETF RateLimit header fields to a response.

    :param response: The response.
    :param state: The bucket's state, from :func:`~smarter.apps.backoffice.mcpserver.protocol.ratelimit.consume`.
    :returns: The same response.
    """
    for name, value in state.headers().items():
        response[name] = value
    return response


def rate_limited(view: SmarterView, state: RateLimitState) -> JsonResponse:
    """
    Return the ``429 Too Many Requests`` response of a request that is over its bucket's limit.

    It carries a JSON-RPC error that says which limit, a ``Retry-After`` header, in seconds, and
    the bucket's RateLimit header fields. The refusal is logged as a warning, with the bucket's
    kind, never its address or key.

    :param view: The view, for logging.
    :param state: The bucket's state, from :func:`~smarter.apps.backoffice.mcpserver.protocol.ratelimit.consume`.
    :returns: The response.
    """
    logger.warning("rate limited a client of %s: %s", type(view).__name__, state.bucket.kind.value)
    error = MCPEndpointBase.error(None, RATE_LIMITED, state.refusal_message())
    body = MCPEndpointBase.dump(error)
    limited = JsonResponse(body, status=HTTPStatus.TOO_MANY_REQUESTS)
    limited["Retry-After"] = str(state.seconds_left)
    with_rate_limit_headers(limited, state)
    return limited


def public_bucket(request: HttpRequest) -> Bucket:
    """
    Return the rate limit bucket of a request to the public endpoint.

    A request that this platform signed, from one of its own MCPClients, counts against its acting
    user, or the platform; any other, including one whose signature isn't valid, against its
    client's address.

    :param request: The request.
    :returns: The bucket.
    """
    signed_acting_user = request.headers.get(ACTING_USER_HEADER)
    if signed_acting_user is not None:
        verified = verify_acting_user(signed_acting_user)
        if verified is not None:
            return acting_user_bucket(verified)
    return address_bucket(request)


def parse_payload(request: HttpRequest) -> tuple[bool, JsonValue]:
    """
    Parse a request's body as JSON.

    :param request: The request.
    :returns: True and the JSON-RPC message, or batch, or False and None if the body is not JSON.
    """
    try:
        payload = json.loads(request.body or b"")
    except ValueError:
        return False, None
    return True, payload


def not_json() -> JsonResponse:
    """
    Return the ``400 Bad Request`` response of a body that is not JSON.

    :returns: The response, with a JSON-RPC parse error.
    """
    error = MCPEndpointBase.error(None, mcp_types.PARSE_ERROR, "the request body is not JSON.")
    body = MCPEndpointBase.dump(error)
    return JsonResponse(body, status=HTTPStatus.BAD_REQUEST)


def answer(payload: JsonValue, server: MCPEndpointBase) -> HttpResponse:
    """
    Answer a request's JSON-RPC message, or batch of messages, with a server.

    Both views end with this, once they have counted the request against its rate limit and, for
    the staff-only endpoint, checked the caller.

    :param payload: The request's body, parsed.
    :param server: The MCP server.
    :returns: The JSON-RPC response, or ``202 Accepted`` if no message needs one.
    """
    response = server.handle(payload)
    if response is None:
        return HttpResponse(status=HTTPStatus.ACCEPTED)
    return JsonResponse(response, safe=False)


def caller_refusal(status: HTTPStatus) -> JsonResponse:
    """
    Return the response of a request to the staff-only endpoint whose caller is refused.

    It carries no RateLimit header fields, so that a caller who isn't one of the platform's staff
    learns nothing about anyone's traffic.

    :param status: ``401 Unauthorized`` or ``403 Forbidden``.
    :returns: The response, with a JSON-RPC error.
    """
    # the status, not the client's IP address, which is personal data.
    logger.warning("refused a request: %s", status)
    if status == HTTPStatus.UNAUTHORIZED:
        message = "this server requires the api key of a staff user, in an Authorization: Token <key> header."
    else:
        message = "this server is for the platform's staff only."
    error = MCPEndpointBase.error(None, UNAUTHORIZED, message)
    body = MCPEndpointBase.dump(error)
    refused = JsonResponse(body, status=status)
    if status == HTTPStatus.UNAUTHORIZED:
        refused["WWW-Authenticate"] = "Token"
    return refused


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class PublicEndpointView(SmarterView):
    """
    The view of the MCPServer's public endpoint, over MCP's Streamable HTTP transport.

    It is public: no authentication, but a rate limit for each client address, or for the user of
    a request that the platform signed. CSRF does not apply, because MCP clients are not browsers
    with a session, and responses are never cached, because each one answers a different JSON-RPC
    message.

    :param repository: From the url: the repository's name, or None for every repository.
    """

    http_method_names = ["post", "options"]
    """Only POST and OPTIONS: GET and DELETE are ``405 Method Not Allowed``, as MCP clients expect of a stateless server."""

    def post(self, request: HttpRequest, repository: Optional[str] = None) -> HttpResponse:
        """
        Answer the JSON-RPC message, or batch of messages, in the request body.

        :param request: The request.
        :param repository: The repository's name, or None for every repository.
        :returns: The JSON-RPC response, or ``202 Accepted`` if no message needs one. An
            unknown repository is ``404 Not Found``, a body that is not JSON is ``400 Bad Request``,
            and a client over its rate limit is ``429 Too Many Requests``.
        """
        is_json, payload = parse_payload(request)
        state = consume(public_bucket(request), tool_calls_in(payload))
        if state.is_over:
            return rate_limited(self, state)
        if not is_json:
            return with_rate_limit_headers(not_json(), state)
        project_repository = None
        if repository is not None:
            project_repository = get_repository(repository)
            if project_repository is None:
                choices = ", ".join(repository_names())
                detail = f"{repository} is not a repository of The Smarter Project: {choices}."
                not_found = JsonResponse({"detail": detail}, status=HTTPStatus.NOT_FOUND)
                return with_rate_limit_headers(not_found, state)
        github_token = bearer_token(request)
        server = PublicEndpoint(project_repository, github_token=github_token)
        response = answer(payload, server)
        return with_rate_limit_headers(response, state)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class StaffEndpointView(SmarterView):
    """
    The view of the MCPServer's staff-only endpoint, over MCP's Streamable HTTP transport, for staff only.

    It checks the caller first: the signed ``X-Smarter-Acting-User`` header that the platform sends
    for the user who is chatting with an LLMClient, or else the api key of the
    ``Authorization: Token`` header, with :func:`staff_user`. A request counts against the acting
    user's rate limit, or the key's, and one without a credential against its address. A wrong
    ``Token`` key never reaches the view: the platform's
    :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware` answers it
    ``401 Unauthorized`` first, as it does on every route. It reads the JSON-RPC only for one of the platform's staff, or for a request
    that the platform signed itself, so that nobody else learns even which tools the server has.
    The server's tools record each call in the audit trail,
    :class:`~smarter.apps.backoffice.mcpserver.models.OperationsToolCall`, under that user.
    """

    http_method_names = ["post", "options"]
    """Only POST and OPTIONS: GET and DELETE are ``405 Method Not Allowed``, as MCP clients expect of a stateless server."""

    def refuse(self, bucket: Bucket, status: HTTPStatus) -> HttpResponse:
        """
        Count a refused request against a bucket, and answer it.

        :param bucket: The request's address, or its key or acting user if they were valid.
        :param status: ``401 Unauthorized`` or ``403 Forbidden``.
        :returns: ``429 Too Many Requests`` if the bucket is over its limit, and else the refusal.
        """
        state = consume(bucket)
        if state.is_over:
            return rate_limited(self, state)
        return caller_refusal(status)

    def post(self, request: HttpRequest) -> HttpResponse:
        """
        Answer the JSON-RPC message, or batch of messages, in the request body, for a staff user.

        :param request: The request.
        :returns: The JSON-RPC response, or ``202 Accepted`` if no message needs one. A request
            without a valid api key or signed acting user is ``401 Unauthorized``, one whose user is
            not one of the platform's staff is ``403 Forbidden``, a client over its rate limit is
            ``429 Too Many Requests``, and a body that is not JSON is ``400 Bad Request``. A request with an api key
            from outside the installation's
            :attr:`~smarter.common.conf.settings.Settings.app_mcpserver_operations_allowed_cidrs`, or its key's
            own allowed networks, is ``403 Forbidden``.
        """
        signed_acting_user = request.headers.get(ACTING_USER_HEADER)
        if signed_acting_user is not None:
            verified = verify_acting_user(signed_acting_user)
            if verified is None:
                return self.refuse(address_bucket(request), HTTPStatus.UNAUTHORIZED)
            bucket = acting_user_bucket(verified)
            user, status = verified_staff_user(verified)
        else:
            # an installation may keep the endpoint to its own networks; signed requests come from the platform.
            if not operations_address_allowed(request):
                return self.refuse(address_bucket(request), HTTPStatus.FORBIDDEN)
            user, status = staff_user(request)
            key = api_key(request)
            if status == HTTPStatus.UNAUTHORIZED or key is None:
                return self.refuse(address_bucket(request), HTTPStatus.UNAUTHORIZED)
            bucket = key_bucket(key)
        if status != HTTPStatus.OK:
            return self.refuse(bucket, status)
        is_json, payload = parse_payload(request)
        state = consume(bucket, tool_calls_in(payload))
        if state.is_over:
            return rate_limited(self, state)
        if not is_json:
            return with_rate_limit_headers(not_json(), state)
        server = StaffEndpoint(user)
        response = answer(payload, server)
        return with_rate_limit_headers(response, state)


__all__ = ["PublicEndpointView", "StaffEndpointView", "answer", "public_bucket", "rate_limited"]
