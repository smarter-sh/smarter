"""
The feedback api: a person's like or dislike of one of the LLM's messages.

Smarter Chat calls it when a person presses a like or dislike button, or swipes a message, which an LLMClient's
``spec.config.feedback`` turns on. See :class:`~smarter.apps.prompt.models.Feedback`.
"""

from typing import Optional, Union

from django.http import HttpRequest, HttpResponseNotAllowed
from pydantic import ValidationError

from smarter.apps.llmclient.models import LLMClient
from smarter.apps.prompt.contract.builders import (
    PromptChatApiBadRequestError,
    PromptChatApiForbiddenError,
    PromptChatApiNotFoundError,
)
from smarter.apps.prompt.contract.models import (
    PromptChatApiFeedback,
    PromptChatApiFeedbackRequest,
    PromptChatApiSmarterFeedback,
)
from smarter.apps.prompt.models import Feedback, Prompt, PromptHistory
from smarter.apps.prompt.views.detailviews.prompt_config_view import PromptConfigView
from smarter.apps.prompt.views.detailviews.prompt_workbench_view import (
    SmarterPromptSession,
)
from smarter.apps.provider.services.text_completion.lib.thread import message_id_of
from smarter.common.const import SmarterHttpMethods
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.journal.context import journal_context
from smarter.lib.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.lib.typing import required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def has_message(history: Optional[PromptHistory], message_id: str) -> bool:
    """
    Whether a chat session's thread has one of the LLM's messages.

    :param history: The session's latest PromptHistory, which has its whole thread, or None before its first prompt.
    :param message_id: The message's id.
    :returns: True if it has the message.
    """
    if history is None or not history.messages:
        return False
    for message in history.messages:
        if message_id_of(message) == message_id:
            return True
    return False


def save_feedback(prompt: Prompt, feedback: PromptChatApiFeedback) -> None:
    """
    Save, change or withdraw a person's vote on a message.

    :param prompt: The chat session.
    :param feedback: The message, and the vote, which is None to withdraw it.
    """
    if feedback.vote is None:
        Feedback.objects.filter(prompt=prompt, message_id=feedback.smarter_message_id).delete()
    else:
        Feedback.objects.update_or_create(
            prompt=prompt, message_id=feedback.smarter_message_id, defaults={"vote": feedback.vote}
        )
    logger.info("prompt %s message %s: %s", prompt.pk, feedback.smarter_message_id, feedback.vote or "withdrawn")


class PromptFeedbackView(PromptConfigView):
    """
    The feedback api: ``/feedback/`` on a deployed LLMClient's host, and ``/api/v1/llm-clients/<hashed_id>/feedback/``.

    It finds the LLMClient, its chat session and the session's user as :class:`PromptConfigView` does, except that it
    never starts a session: the request's ``session_key`` must be that of a session with the LLMClient, of the same
    user. The journal records each vote, under the LLMClient and the configuration's command, because only a request that
    reaches an LLM is journaled as a prompt. Its ``smarter_feedback`` key says what it is, and its message's id is also in
    the entry of the prompt that the LLM answered with that message.
    """

    @property
    def formatted_class_name(self) -> str:
        """Returns a formatted string of the class name for logging purposes."""
        class_name = f"{__name__}.{PromptFeedbackView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def start_session(self, request: HttpRequest, llmclient: Optional[LLMClient]) -> SmarterPromptSession:
        """
        Continue the chat session of the request's user.

        :param request: The incoming HTTP request.
        :param llmclient: The LLMClient, or None if the request's url names none.
        :returns: The session.
        :raises PromptChatApiError: If the user may not chat with the LLMClient, or the session doesn't exist, or is
            somebody else's.
        """
        end_user = self.authorize(request, llmclient)
        session_key = self.session_key
        sessions = Prompt.objects.filter(
            session_key=session_key, llmclient=llmclient, end_user=end_user.key if end_user else ""
        )
        if not session_key or not sessions.exists():
            raise PromptChatApiNotFoundError("Chat session not found.")
        return SmarterPromptSession(
            request,
            session_key=session_key,
            llmclient=llmclient,
            end_user=end_user.key if end_user else "",
        )

    def config_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Save the person's vote.

        :param request: The request, whose body is a
            :class:`~smarter.apps.prompt.contract.models.PromptChatApiFeedbackRequest`.
        :returns: ``{"data": {"smarter_feedback": <the message's id and its vote>}}``, or an error response.
        """
        llmclient = required(self.llmclient, "llmclient")
        with journal_context(llmclient.record_locator):
            if not llmclient.feedback_buttons and not llmclient.feedback_swipe:
                return self.error_response(request, PromptChatApiForbiddenError("This LLMClient takes no feedback."))
            try:
                body = PromptChatApiFeedbackRequest.model_validate(self.data)
            except ValidationError as e:
                # the fields that are wrong, without their values.
                fields = sorted({".".join(str(part) for part in error["loc"]) or "body" for error in e.errors()})
                message = f"The feedback is invalid. Check: {', '.join(fields)}."
                return self.error_response(request, PromptChatApiBadRequestError(message))
            feedback = body.smarter_feedback
            session = required(self.session, "session")
            chat_helper = required(session.chat_helper, "chat_helper")
            if not has_message(chat_helper.latest_prompt_history, feedback.smarter_message_id):
                return self.error_response(request, PromptChatApiNotFoundError("Message not found."))
            save_feedback(required(session.prompt, "prompt"), feedback)
            result = PromptChatApiSmarterFeedback(smarter_feedback=feedback)
            data = {"data": result.model_dump(mode="json")}
            return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)

    # pylint: disable=unused-argument
    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponseNotAllowed:
        """Refuse a GET, which must not change a vote, whatever the platform's other chat apis allow."""
        return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])


__all__ = ["PromptFeedbackView", "has_message", "save_feedback"]
