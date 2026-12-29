"""
The authentication of a chat request: which user of the embedding application sent it, if any.

The configuration and prompt apis of the chat call :func:`authenticate_end_user` for each request.
"""

from typing import Optional

from django.http import HttpRequest

from smarter.apps.backoffice.llmtool.end_user import EndUser
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .const import END_USER_TOKEN_HEADER
from .errors import PromptChatApiUnauthorizedError
from .tokens import verify_end_user_token


def authenticate_end_user(
    request: HttpRequest, llmclient: LLMClient, is_platform_request: bool = False
) -> Optional[EndUser]:
    """
    Return the user of the application that embeds the chat, or None if the session is anonymous.

    ``spec.config.authentication`` of the LLMClient determines whether a token is ignored, optional or required. An
    invalid token is refused even if it is optional: the application intended to identify its user, so the session must
    not become an anonymous one without notice.

    :param request: The request to the configuration or prompt api.
    :param llmclient: The LLMClient.
    :param is_platform_request: Whether an authenticated Smarter user sent the request to the platform's own api, e.g.
        from the workbench or with the cli. Such a request does not need a token.
    :returns: The user, or None.
    :raises PromptChatApiUnauthorizedError: If the token is invalid, or if it is required and missing.
    """
    modes = LLMClient.AuthenticationModes
    if llmclient.authentication_mode == modes.ANONYMOUS:
        return None
    token = request.headers.get(END_USER_TOKEN_HEADER, "").strip()
    if token:
        return verify_end_user_token(llmclient, token)
    if llmclient.authentication_mode == modes.REQUIRED and not is_platform_request:
        raise PromptChatApiUnauthorizedError("Please sign in to chat.")
    return None


__all__ = ["authenticate_end_user"]
