"""
Functions that prompt an LLMClient in-process, with the same provider handler as the chat API.

The prompt runs as the LLMClient's owner, without an API key or an HTTP request. The package's docstring,
:mod:`smarter.apps.frontoffice.llmclient.prompting`, describes when to use them.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING, Optional

from smarter.apps.backoffice.llmtool.end_user import EndUser
from smarter.apps.backoffice.prompt.contract.builders import prompt_result_v2
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiMessage,
    PromptChatApiPromptRequest,
    PromptChatApiPromptResult,
    PromptChatApiToolDecision,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientPlugin
from smarter.common.utils import hash_factory
from smarter.lib import logging
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType

from .const import PLATFORM_IP_ADDRESS
from .context import prompt_context
from .errors import SmarterLLMClientPromptError

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.approvals.context import ApprovalDecision

logger = logging.getSmarterLogger(__name__)


def new_session(llmclient: LLMClient, url: str, user_agent: str, is_permanent: bool = False) -> Prompt:
    """
    Create a chat session of an LLMClient, which belongs to the LLMClient's owner.

    :param llmclient: The LLMClient.
    :param url: The url that the session is recorded with, e.g. the API url of an Orchestrator's run.
    :param user_agent: The feature of the platform that creates the session, e.g. ``smarter-orchestrator``.
    :param is_permanent: Whether to exempt the session from the purge of the prompt history, because the caller deletes
        it.
    :returns: The session.
    """
    session_key = hash_factory(length=64)
    prompt = Prompt.objects.create(
        session_key=session_key,
        user_profile=llmclient.user_profile,
        llmclient=llmclient,
        ip_address=PLATFORM_IP_ADDRESS,
        user_agent=user_agent,
        url=url,
        is_permanent=is_permanent,
    )
    return prompt


def send_message(
    session: Prompt,
    message: str,
    acting: Optional[User] = None,
    prompting_user_profile: Optional[UserProfile] = None,
    source: str = "",
) -> PromptChatApiPromptResult:
    """
    Send a user message to the LLMClient of a session, as the LLMClient's owner, and return the result.

    The LLMClient's system prompt, plugins, guardrails, budgets and chat history apply. Several messages in the same
    session form a conversation.

    If the handler raises an exception, the error contains only the name of its class, since its message may quote the
    LLM provider.

    :param session: The session, from :func:`new_session`.
    :param message: The user message.
    :param acting: The user on whose behalf the platform sends the message, whom MCP servers are told of, or None.
    :param prompting_user_profile: The profile that is charged for the prompt, e.g. that of the person whose
        conversation started an Orchestrator's run, or None for the LLMClient's owner.
    :param source: The part of the platform that wrote the message, e.g. ``team``, so that the chat doesn't display it
        as the person's own, or an empty string.
    :returns: The result: the new messages, the completion and the tools.
    :raises SmarterLLMClientPromptError: If the prompt fails.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.harness.providers import (
        smarter_compatible_client,
    )
    from smarter.apps.backoffice.prompt.experiments import session_settings

    llmclient = session.llmclient
    logger.debug("prompting LLMClient %s", llmclient.name)
    # the provider of the session's settings, which the variant of the LLMClient's A/B test may change.
    settings = session_settings(session)
    handler = smarter_compatible_client.get_smarter_harness(request=None, provider_name=settings.provider)
    plugins = LLMClientPlugin.plugins(llmclient=llmclient)
    request = PromptChatApiPromptRequest(
        session_key=session.session_key, messages=[PromptChatApiMessage.model_validate(user_message(message))]
    )
    data = request.model_dump(exclude_none=True)
    try:
        with prompt_context(session, acting=acting, source=source):
            response = handler(
                llmclient.user_profile,
                session,
                data,
                plugins=plugins,
                prompting_user_profile=prompting_user_profile,
            )
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("LLMClient %s failed: %s", llmclient.name, type(e).__name__)
        raise SmarterLLMClientPromptError(f"LLMClient {llmclient.name} failed: {type(e).__name__}") from e
    result, error, _ = prompt_result_v2(response)
    if error:
        description = str(error.get("description") or "The LLM provider failed.")
        raise SmarterLLMClientPromptError(description)
    retval = PromptChatApiPromptResult.model_validate(result)
    return retval


def send_decision(
    session: Prompt,
    decision: "ApprovalDecision",
    acting: Optional[User] = None,
    end_user: Optional[EndUser] = None,
    shows_content_choices: bool = False,
    prompting_user_profile: Optional[UserProfile] = None,
    smarter_api_key: Optional[SmarterAuthToken] = None,
) -> SmarterDictType:
    """
    Complete a prompt that waited for a person's approval of a tool call, with their decision.

    It sends the session's next prompt in the form in which a chat client confirms a tool call: no message, only the
    decision. If the call was approved, it runs, and otherwise the LLM is told that it was denied. The prompt is charged
    as the original one would have been: to ``prompting_user_profile``, or else to the LLMClient's owner, and to
    ``smarter_api_key``.

    :func:`smarter.apps.backoffice.llmtool.approvals.decisions.finish_prompt` calls it, inside the decision's context.

    :param session: The session whose prompt waits.
    :param decision: The decision.
    :param acting: The user who was chatting, or None for an anonymous visitor.
    :param end_user: The signed-in user of the application that embeds the chat, or None.
    :param shows_content_choices: Whether the client can display the LLM's questions with options.
    :param prompting_user_profile: The profile of the person who prompted from the workbench, or None.
    :param smarter_api_key: The Smarter API key that authenticated the original prompt, or None.
    :returns: The handler's response, in the form in which the chat API's view receives it.
    :raises SmarterLLMClientPromptError: If the response isn't a dictionary, or its status isn't ``200``, e.g. because
        the tool call no longer waits. An exception of the handler itself is not converted.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.harness.providers import (
        smarter_compatible_client,
    )
    from smarter.apps.backoffice.prompt.experiments import session_settings

    llmclient = session.llmclient
    settings = session_settings(session)
    handler = smarter_compatible_client.get_smarter_harness(request=None, provider_name=settings.provider)
    plugins = LLMClientPlugin.plugins(llmclient=llmclient)
    answer = "allow" if decision.allows else "deny"
    confirmation = PromptChatApiToolDecision(toolCallId=decision.tool_call_id, decision=answer)
    request = PromptChatApiPromptRequest(session_key=session.session_key, messages=[], confirmation=confirmation)
    data = request.model_dump(exclude_none=True)
    with prompt_context(session, acting=acting, end_user=end_user, shows_content_choices=shows_content_choices):
        response = handler(
            llmclient.user_profile,
            session,
            data,
            plugins=plugins,
            prompting_user_profile=prompting_user_profile,
            smarter_api_key=smarter_api_key,
        )
    if not isinstance(response, dict):
        raise SmarterLLMClientPromptError(f"LLMClient {llmclient.name} returned a {type(response).__name__}.")
    status = response.get("statusCode")
    if status != HTTPStatus.OK:
        raise SmarterLLMClientPromptError(f"LLMClient {llmclient.name} answered the decision with status {status}.")
    return response


def prompt_in_process(llmclient: LLMClient, message: str, url: str, user_agent: str) -> PromptChatApiPromptResult:
    """
    Send one user message to an LLMClient in a new session, as the LLMClient's owner, and return the result.

    :param llmclient: The LLMClient.
    :param message: The user message.
    :param url: The url that the session is recorded with. See :func:`new_session`.
    :param user_agent: The feature of the platform that sends the message. See :func:`new_session`.
    :returns: The result: the new messages, the completion and the tools.
    :raises SmarterLLMClientPromptError: If the prompt fails.
    """
    session = new_session(llmclient, url, user_agent)
    result = send_message(session, message)
    return result


__all__ = ["new_session", "prompt_in_process", "send_decision", "send_message"]
