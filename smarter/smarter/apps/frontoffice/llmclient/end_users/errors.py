"""The error of a chat request whose user isn't known."""

from http import HTTPStatus

from smarter.apps.backoffice.prompt.contract.builders import PromptChatApiError


class PromptChatApiUnauthorizedError(PromptChatApiError):
    """
    The LLMClient's user isn't known: their token is missing, has expired, or isn't valid.

    The chat asks the page for a new token and tries once more.
    """

    status = HTTPStatus.UNAUTHORIZED.value


__all__ = ["PromptChatApiUnauthorizedError"]
