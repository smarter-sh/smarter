"""
The feedback api: a person's vote on one of the LLM's messages, or their pick of a side-by-side pair.

Smarter Chat calls it in three cases:

- A person presses a like or dislike button, or swipes a message, which an LLMClient's ``spec.config.feedback`` turns
  on. See :class:`~smarter.apps.backoffice.prompt.models.Feedback`.
- A person picks one of the two answers of a side-by-side A/B test's pair, both, or neither. See
  :mod:`smarter.apps.backoffice.prompt.experiments`.
- A visitor asks the LLMClient to forget them, which deletes the profile that ``spec.config.profile`` keeps. See
  :mod:`smarter.apps.backoffice.visitor.visitors`.
"""

from collections.abc import Sequence
from typing import Optional, Union

from django.http import HttpRequest, HttpResponseNotAllowed
from pydantic import ValidationError
from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.content_choices import content_choice_from_model
from smarter.apps.backoffice.prompt.contract.builders import (
    PromptChatApiBadRequestError,
    PromptChatApiForbiddenError,
    PromptChatApiNotFoundError,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
    PromptChatApiFeedback,
    PromptChatApiFeedbackRequest,
    PromptChatApiForgetRequest,
    PromptChatApiPickRequest,
    PromptChatApiSmarterContentChoice,
    PromptChatApiSmarterFeedback,
    PromptChatApiSmarterForgotten,
)
from smarter.apps.backoffice.prompt.experiments import save_pick, side_by_side_choice
from smarter.apps.backoffice.prompt.models import Feedback, Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    message_id_of,
)
from smarter.apps.backoffice.visitor.tasks.queue import queue_count_visitor_profile
from smarter.apps.backoffice.visitor.visitors import forget_visitor, link_visitor
from smarter.apps.core.journal.context import journal_context
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.const import SmarterHttpMethods
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import required

from .prompt_config_view import (
    PromptConfigView,
)
from .prompt_workbench_view import (
    SmarterPromptSession,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def has_message(thread: Sequence[SmarterThreadMessage], message_id: str) -> bool:
    """
    Whether a chat session's thread has one of the LLM's messages.

    :param thread: The session's thread, empty before its first prompt.
    :param message_id: The message's id.
    :returns: True if it has the message.
    """
    for message in thread:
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
    # the profile of the visitor whom the session names, if any, counts the vote as it is now.
    queue_count_visitor_profile(prompt.visitor_id)  # type: ignore[attr-defined]


class PromptFeedbackView(PromptConfigView):
    """
    The feedback api of a chat.

    Its urls are ``/feedback/`` on a deployed LLMClient's host, and ``/api/v1/llm-clients/<hashed_id>/feedback/``.

    It finds the LLMClient, its chat session and the session's user as :class:`PromptConfigView` does, except that it
    never starts a session: the request's ``session_key`` must be that of a session with the LLMClient, of the same
    user.

    The journal records each vote, under the LLMClient and the configuration's command, because only a request that
    reaches an LLM is journaled as a prompt. Its ``smarter_feedback`` key says what it is, and its message's id is also
    in the entry of the prompt that the LLM answered with that message.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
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
        session = SmarterPromptSession(
            request,
            session_key=session_key,
            llmclient=llmclient,
            end_user=end_user.key if end_user else "",
        )
        # a request to forget the visitor mustn't make them a visitor again.
        if session.prompt is not None and not self.is_forget_request:
            link_visitor(request, session.prompt)
        return session

    @property
    def is_forget_request(self) -> bool:
        """Whether the request asks the LLMClient to forget the visitor: see :meth:`forget_response`."""
        if not isinstance(self.data, dict):
            return False
        return _InternalKeys.SMARTER_FORGET_ME_KEY in self.data

    def config_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Save the person's vote, or their pick of a side-by-side pair.

        :param request: The request, whose body is a
            :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiFeedbackRequest`, or, for a pick, a
            :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiPickRequest`.
        :returns: ``{"data": {"smarter_feedback": <the message's id and its vote>}}``, or, for a pick, the pair, or an
            error response.
        """
        llmclient = required(self.llmclient, "llmclient")
        with journal_context(llmclient.record_locator):
            # a visitor may ask to be forgotten whatever the LLMClient's settings are now.
            if self.is_forget_request:
                return self.forget_response(request)
            if not llmclient.feedback_buttons and not llmclient.feedback_swipe:
                return self.error_response(request, PromptChatApiForbiddenError("This LLMClient takes no feedback."))
            # a request with an answer picks one of a side-by-side pair's answers. Any other is a vote.
            is_pick = isinstance(self.data, dict) and _InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY in self.data
            try:
                if is_pick:
                    pick = PromptChatApiPickRequest.model_validate(self.data)
                    return self.pick_response(request, pick.smarter_content_choice_answer)
                body = PromptChatApiFeedbackRequest.model_validate(self.data)
            except ValidationError as e:
                # the fields that are wrong, without their values.
                fields = sorted({".".join(str(part) for part in error["loc"]) or "body" for error in e.errors()})
                message = f"The feedback is invalid. Check: {', '.join(fields)}."
                return self.error_response(request, PromptChatApiBadRequestError(message))
            feedback = body.smarter_feedback
            session = required(self.session, "session")
            chat_helper = required(session.chat_helper, "chat_helper")
            if not has_message(chat_helper.prompt_history, feedback.smarter_message_id):
                return self.error_response(request, PromptChatApiNotFoundError("Message not found."))
            save_feedback(required(session.prompt, "prompt"), feedback)
            result = PromptChatApiSmarterFeedback(smarter_feedback=feedback)
            data = {"data": result.model_dump(mode="json")}
            return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)

    def pick_response(
        self, request: HttpRequest, answer: PromptChatApiContentChoiceAnswer
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Save the person's pick of one of a side-by-side pair's answers, both, or neither.

        :param request: The request.
        :param answer: The pick, whose message id is that of the message that shows the pair.
        :returns: ``{"data": {"smarter_content_choice": <the pair, with its pick>}}``, or an error response.
        """
        session = required(self.session, "session")
        prompt = required(session.prompt, "prompt")
        choice = side_by_side_choice(prompt, answer.smarter_message_id)
        if choice is None:
            return self.error_response(request, PromptChatApiNotFoundError("Message not found."))
        try:
            save_pick(choice, answer)
        except SmarterValueError as e:
            return self.error_response(request, PromptChatApiBadRequestError(str(e)))
        # save_pick() gave the choice its pick, as the chat restores it.
        answered = content_choice_from_model(choice, waiting=False)
        result = PromptChatApiSmarterContentChoice(smarter_content_choice=answered)
        data = {"data": result.model_dump(mode="json")}
        return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)

    def forget_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Delete the profile of the visitor whom the request names, at their request.

        :param request: The request, whose body is a
            :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiForgetRequest`.
        :returns: ``{"data": {"smarter_forgotten": <whether there was a profile>}}``, or an error response.
        """
        try:
            PromptChatApiForgetRequest.model_validate(self.data)
        except ValidationError:
            return self.error_response(request, PromptChatApiBadRequestError("The request to forget is invalid."))
        session = required(self.session, "session")
        prompt = required(session.prompt, "prompt")
        llmclient = required(self.llmclient, "llmclient")
        forgotten = forget_visitor(request, llmclient, prompt.end_user)
        result = PromptChatApiSmarterForgotten(smarter_forgotten=forgotten)
        data = {"data": result.model_dump(mode="json")}
        return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)

    # pylint: disable=unused-argument
    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponseNotAllowed:
        """
        Refuse a ``GET``, which must not change a vote, whatever the platform's other chat apis allow.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: ``405 Method Not Allowed``.
        """
        return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])


__all__ = ["PromptFeedbackView", "has_message", "save_feedback"]
