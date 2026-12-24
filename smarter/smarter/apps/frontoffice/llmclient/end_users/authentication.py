"""Return the user of the application that embeds an LLMClient's chat, or None for an anonymous session."""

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
    Return the user of the application that embeds the LLMClient's chat, or None for an anonymous session.

    A token that isn't valid is refused, even if the LLMClient doesn't require one: the page meant to identify its
    user, so the session must not quietly become an anonymous one.

    :param request: The configuration or prompt api's request.
    :param llmclient: The LLMClient.
    :param is_platform_request: Whether a user of Smarter itself sent the request to the platform's own api, e.g. from
        the workbench, or with the cli. They need no token.
    :returns: The user, or None.
    :raises PromptChatApiUnauthorizedError: If the token is missing and required, or isn't valid.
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
