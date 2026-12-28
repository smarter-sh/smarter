"""
Functions that prompt an LLMClient through its chat API, as any other client does, which also tests the API.

``manage.py verify_stackademy`` uses them. The rest of the platform prompts LLMClients in-process:
:mod:`smarter.apps.frontoffice.llmclient.prompting.in_process`.
"""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from pydantic import ValidationError
from rest_framework.test import APIClient

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiMessage,
    PromptChatApiPromptRequest,
    PromptChatApiPromptResponse,
    PromptChatApiPromptResult,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib import logging
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType

from .const import CHAT_CONTRACT_V2
from .errors import SmarterLLMClientPromptError

logger = logging.getSmarterLogger(__name__)


@contextmanager
def single_use_api_key(user_profile: UserProfile, name: str) -> Generator[str]:
    """
    Create an API key for the duration of the ``with`` block, and delete it afterwards, even if the block raises.

    .. code-block:: python

        with single_use_api_key(llmclient.user_profile, "verify_stackademy") as token_key:
            result = prompt_llmclient(llmclient, token_key, "Hello, World!")

    :param user_profile: The profile of the key's user, usually the LLMClient's owner.
    :param name: The name of the key, in snake_case, e.g. that of the command that uses it.
    :yields: The key, for an ``Authorization: Token <key>`` header.
    """
    token_record, token_key = SmarterAuthToken.objects.create(  # type: ignore[call-arg]
        user_profile=user_profile,
        name=name,
        user=user_profile.user,
        description=f"DELETE ME: single-use key created by {name}",
    )
    try:
        yield token_key
    finally:
        token_record.delete()


def prompt_llmclient(llmclient: LLMClient, token_key: str, prompt: str) -> PromptChatApiPromptResult:
    """
    Send a prompt to an LLMClient in a new session, through its chat API, and return the result.

    It requests the configuration API for a session key, and then the prompt API, in version 2 of the chat contract.
    Django REST Framework's test client sends the requests, so they are handled in the same process, without the
    network.

    :param llmclient: The LLMClient.
    :param token_key: The API key of a user who may prompt the LLMClient.
    :param prompt: The user's message.
    :returns: The result: the new messages, the completion and the tools.
    :raises SmarterLLMClientPromptError: If a response's status isn't ``200``, or the prompt API's response is invalid.
    """
    client = APIClient()
    headers = {"Authorization": f"Token {token_key}", "X-Smarter-Capabilities": CHAT_CONTRACT_V2}
    if smarter_settings.environment in SmarterEnvironments.aws_environments:
        headers["Host"] = smarter_settings.environment_platform_domain

    def post(path: str, body: SmarterDictType) -> SmarterDictType:
        """
        Send a request to one of the LLMClient's endpoints.

        :param path: The endpoint, e.g. ``prompt/``.
        :param body: The request's JSON.
        :returns: The response's JSON.
        :raises SmarterLLMClientPromptError: If the response's status isn't ``200``.
        """
        url = f"/api/v1/llm-clients/{llmclient.id}/{path}"
        response = client.post(url, data=body, format="json", headers=headers)  # type: ignore[arg-type]
        if response.status_code != HTTPStatus.OK:
            content = response.content.decode()
            raise SmarterLLMClientPromptError(
                f"LLMClient {llmclient.name} {path} failed with status {response.status_code}: {content}"
            )
        return response.json()

    logger.debug("prompting LLMClient %s", llmclient.name)
    config = post("config/", {"session_key": None})
    session_key = config["data"]["session_key"]
    request = PromptChatApiPromptRequest(
        session_key=session_key, messages=[PromptChatApiMessage.model_validate(user_message(prompt))]
    )
    body = post("prompt/", request.model_dump(exclude_none=True))
    try:
        response = PromptChatApiPromptResponse.model_validate(body)
    except ValidationError as e:
        raise SmarterLLMClientPromptError(f"LLMClient {llmclient.name} returned an invalid prompt response: {e}") from e
    return response.data


__all__ = ["prompt_llmclient", "single_use_api_key"]
