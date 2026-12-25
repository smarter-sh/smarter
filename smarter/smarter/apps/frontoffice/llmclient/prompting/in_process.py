"""Prompt an LLMClient in-process, through the provider's handler that the chat api calls, as the LLMClient's owner."""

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
    Create a ``Prompt`` session of an LLMClient, owned by the LLMClient's owner.

    :param llmclient: The LLMClient.
    :param url: Where the session comes from, e.g. the api url of an Orchestrator's run.
    :param user_agent: Which feature of the platform opened it, e.g. ``smarter-orchestrator``.
    :param is_permanent: Whether the prompt history's purge leaves the session alone, because the caller deletes it.
    :returns: The session.
    :rtype: Prompt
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
    Send one user message to a session's LLMClient, in-process, as the LLMClient's owner.

    It calls the provider's handler that the chat api calls, so the LLMClient's system prompt,
    plugins, guardrails, budgets and chat history apply. A session that is sent several messages
    keeps its conversation.

    Any failure raises :class:`SmarterLLMClientPromptError`. An unexpected exception's message
    isn't kept, only its class: it may quote the LLM provider.

    :param session: The session, from :func:`new_session`.
    :param message: The user message.
    :param acting: The user on whose behalf the platform prompts, whom MCP servers learn of, or
        None for nobody in particular.
    :param prompting_user_profile: The profile that pays for the prompt, e.g. that of the signed-in person whose
        conversation started an Orchestrator's run, or None for the LLMClient's owner.
    :param source: What of the platform wrote the message, e.g. ``team``, which the chat then doesn't show as the
        person's, or empty.
    :returns: The prompt's result: the messages that it added, the completion, the tools.
    :rtype: PromptChatApiPromptResult
    :raises SmarterLLMClientPromptError: If the prompt failed.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.prompt.experiments import session_settings
    from smarter.apps.backoffice.provider.services.text_completion.providers import (
        smarter_compatible_client,
    )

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
    Finish a session's prompt that waited for an approver, in-process, with the request's decision.

    It sends the session's next prompt as the person's own client would answer a confirmation: no message, and the
    decision, which runs the call or tells the LLM why it didn't. It is charged as the prompt that waited would have
    been: to ``prompting_user_profile`` in the workbench, or the LLMClient's owner, and to ``smarter_api_key``. See
    :func:`smarter.apps.backoffice.llmtool.approvals.decisions.finish_prompt`, which calls it inside the decision's
    context.

    :param session: The session whose prompt waits.
    :param decision: The request's decision.
    :param acting: The user who was chatting, or None for an anonymous visitor.
    :param end_user: The chat's signed-in end user, or None.
    :param shows_content_choices: Whether the session's client can display the LLM's questions.
    :param prompting_user_profile: The profile of the person who prompted from the workbench, or None.
    :param smarter_api_key: The Smarter API key that authenticated the prompt, or None.
    :returns: The harness's response, as the chat api's view receives it.
    :raises SmarterLLMClientPromptError: If the prompt failed, e.g. because the call no longer waits in the thread.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.prompt.experiments import session_settings
    from smarter.apps.backoffice.provider.services.text_completion.providers import (
        smarter_compatible_client,
    )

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
    Send one user message to an LLMClient, in a new session, in-process, as the LLMClient's owner.

    :param llmclient: The LLMClient.
    :param message: The user message.
    :param url: Where the session comes from. See :func:`new_session`.
    :param user_agent: Which feature of the platform prompts. See :func:`new_session`.
    :returns: The prompt's result.
    :rtype: PromptChatApiPromptResult
    :raises SmarterLLMClientPromptError: If the prompt failed.
    """
    session = new_session(llmclient, url, user_agent)
    result = send_message(session, message)
    return result


__all__ = ["new_session", "prompt_in_process", "send_decision", "send_message"]
