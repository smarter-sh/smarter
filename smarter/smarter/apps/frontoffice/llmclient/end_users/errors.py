"""The error that a chat request receives when its user cannot be authenticated."""

from http import HTTPStatus

from smarter.apps.backoffice.prompt.contract.builders import PromptChatApiError


class PromptChatApiUnauthorizedError(PromptChatApiError):
    """
    The user's token is missing, has expired or is invalid.

    The chat responds to this error by requesting a new token from the page, and repeats the request once.
    """

    status = HTTPStatus.UNAUTHORIZED.value
    """The HTTP status of the response, ``401 Unauthorized``."""


__all__ = ["PromptChatApiUnauthorizedError"]
