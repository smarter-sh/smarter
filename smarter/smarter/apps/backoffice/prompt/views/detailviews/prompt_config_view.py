# pylint: disable=W0613,C0302
"""
The chat's configuration api: :class:`PromptConfigView`.

Smarter Chat calls it when it opens. The response has everything that the chat needs to render an LLMClient: its
settings and styles, the session key, and the session's messages.
"""

from typing import Optional, Union

from django.db.models import QuerySet
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseNotAllowed,
    JsonResponse,
)
from pydantic import ValidationError

from smarter.apps.backoffice.llmtool.approvals.requests import (
    confirmation_of,
    pending_approval_of,
)
from smarter.apps.backoffice.llmtool.models import (
    PluginSelectorHistory,
)
from smarter.apps.backoffice.orchestrator.notes import with_run_notes
from smarter.apps.backoffice.prompt.content_choices import content_choice_from_model
from smarter.apps.backoffice.prompt.contract.builders import (
    PromptChatApiError,
    PromptChatApiForbiddenError,
    PromptChatApiInternalError,
    PromptChatApiNotFoundError,
    chat_error_response,
    requested_contract,
)
from smarter.apps.backoffice.prompt.contract.const import (
    CHAT_CONTRACT_V1,
    CHAT_CONTRACT_V2,
    VERBOSE_PARAMETER,
    VERBOSE_VALUES,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiConfig,
    PromptChatApiExtensionList,
    PromptChatApiFeedback,
    PromptChatApiFeedbackSettings,
    PromptChatApiHistory,
    PromptChatApiInterviewProgress,
    PromptChatApiListMetaData,
    PromptChatApiLLMClient,
    PromptChatApiLLMClientExtension,
    PromptChatApiLLMClientPlugin,
    PromptChatApiLLMClientRequest,
    PromptChatApiMetaData,
    PromptChatApiPluginList,
    PromptChatApiPluginSelection,
    PromptChatApiPromptPluginUsage,
    PromptChatApiPromptToolCall,
    PromptChatApiSmarterContentChoice,
    PromptChatApiSmarterFeedback,
    PromptChatApiToolConfirmation,
)
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    Feedback,
    Prompt,
)
from smarter.apps.backoffice.prompt.signals import prompt_config_invoked
from smarter.apps.backoffice.prompt.turns import is_from_platform
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    displayed,
    pending_tool_calls,
)
from smarter.apps.backoffice.visitor.visitors import link_visitor
from smarter.apps.core.account.models import get_resolved_user
from smarter.apps.core.account.views.base import SmarterOptionallyAuthenticatedApiView
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.platform.api.helpers import UnauthenticatedPermissionClass
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.steps import progress_of
from smarter.apps.frontoffice.llmclient.end_users import EndUser, authenticate_end_user
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientExtensions,
    LLMClientHelper,
    LLMClientPlugin,
    LLMClientRequests,
    get_cached_llmclient_by_request,
    get_cached_llmclient_tool_counts,
)
from smarter.apps.frontoffice.llmclient.serializers import (
    LLMClientConfigSerializer,
)
from smarter.common.conf import smarter_settings
from smarter.common.const import (
    SmarterHttpMethods,
)
from smarter.common.helpers.url_helpers import clean_url
from smarter.common.utils import is_authenticated_request, mask_identifier
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.logging.redis_log_handler import session_key_context, valid_session_key
from smarter.lib.typing import SmarterDictType

from .prompt_workbench_view import (
    SmarterPromptSession,
)

MAX_RETURNED_PLUGINS = 10
"""The most plugins, and the most extensions, that the configuration lists."""


def should_log(level):
    """
    Return whether the module's DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``PROMPT_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def should_log_verbose(level):
    """
    Return whether the module's verbose messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if ``smarter_settings.verbose_logging`` is on.
    """
    return smarter_settings.verbose_logging


verbose_logger = logging.getSmarterLogger(__name__, condition_func=should_log_verbose)


class PromptConfigView(SmarterOptionallyAuthenticatedApiView):
    """
    Return the configuration of an LLMClient's chat, and start or continue the chat session.

    Smarter Chat calls the view each time that it opens, so it does as little work as it can: the diagnostic parts,
    which only the workbench's Console displays, are built only for a client that asks for them (:attr:`verbose`).

    **The urls**

    - ``/config/`` on a deployed LLMClient's host, or its custom domain. Pages that embed the chat call it, and receive
      the public configuration.
    - ``/api/v1/llm-clients/<hashed_id>/config/`` and ``/workbench/llm-clients/<hashed_id>/config/``. The user must be
      able to read the LLMClient, and receives the complete configuration.

    **The chat session**

    The client keeps the session key, and sends it with each request. A request without a key, with the key of another
    LLMClient's or another user's session, or with ``new_session``, gets a new one: see :class:`SmarterPromptSession`.

    **The response**

    The body is ``{"data": ...}``, a :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiConfig`:

    - ``session_key``: the key of the chat session.
    - ``llmclient``: the LLMClient's settings.
    - ``history``: the session's messages, votes and questions, and, with ``?verbose=true``, its tool calls.
    - ``meta_data``: the LLMClient's state.
    - ``plugins`` and ``extensions``: their counts, and, with ``?verbose=true``, a limited list of each.
    - ``sandbox_mode`` and ``debug_mode``: how the chat was opened.

    An LLMClient that doesn't exist, or is hidden from the user, is a ``404``. One that requires authentication is a
    ``403`` for an unauthenticated request.
    """

    authentication_classes = None
    permission_classes = (UnauthenticatedPermissionClass,)

    thing: Optional[SmarterJournalThings] = None
    """What the journal records that the request is about."""

    command: Optional[SmarterJournalCliCommands] = None
    """The command that the journal records."""

    session: Optional[SmarterPromptSession] = None
    """The request's chat session, once :meth:`start_session` has found or started it."""

    legacy_keys: bool = True
    """
    Whether version 1 of the contract names an LLMClient ``chatbot``, as older versions of the React app expect.

    The cli passes ``as_view(legacy_keys=False)``.
    """
    include_diagnostics: bool = False
    """
    Whether to return the complete configuration, whatever url the LLMClient was found by.

    The cli passes ``as_view(include_diagnostics=True)``. See :meth:`full_config`.
    """
    contract: int = CHAT_CONTRACT_V1
    """The version of the contract that the client asked for.

    See :func:`~smarter.apps.backoffice.prompt.contract.builders.requested_contract`.
    """
    resolved_by_id: bool = False
    """Whether the LLMClient was found by its id or hashed id, which also checks that the user may read it."""
    verbose_requested: bool = False
    """Whether the request's query string has ``?verbose=true``.

    See :attr:`verbose`.
    """
    llmclient_name: Optional[str] = None
    """The LLMClient's name, from the url or the LLMClient."""

    _llmclient_helper: Optional[LLMClientHelper] = None
    _llmclient: Optional[LLMClient] = None

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        class_name = f"{__name__}.{PromptConfigView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def llmclient(self) -> Optional[LLMClient]:
        """
        Return the LLMClient whose chat is configured.

        :returns: The LLMClient, or None before it is found.
        """
        return self._llmclient

    @property
    def llmclient_helper(self) -> Optional[LLMClientHelper]:
        """
        Return the helper of the request's LLMClient, created on first use.

        It is built from the LLMClient, or, without one, from the name in the url or the request.

        :returns: The LLMClientHelper.
        """
        # "is not None", not truthiness, here and below: see the comment in dispatch_config().
        if self._llmclient_helper is not None:
            return self._llmclient_helper
        if self.llmclient:
            # throw everything but the kitchen sink at the LLMClientHelper
            self._llmclient_helper = LLMClientHelper(
                request=self.smarter_request,
                session_key=self.session.session_key if self.session else None,
                name=self._llmclient.name if self._llmclient else self.llmclient_name,
                llmclient_id=self._llmclient.id if self._llmclient else None,  # type: ignore[union-attr]
                account=self.account,
                user=self.user,
                user_profile=self.user_profile,
            )
        else:
            self._llmclient_helper = LLMClientHelper(
                request=self.smarter_request,
                name=self.llmclient_name or self.smarter_request_llmclient_name,
                session_key=self.session.session_key if self.session else None,
                account=self.account,
                user=self.user,
                user_profile=self.user_profile,
            )
        if self._llmclient_helper is not None:
            logger.debug(
                "property - instantiated LLMClientHelper with llmclient=%s, name=%s",
                self._llmclient_helper.llmclient,
                self._llmclient_helper.name,
            )
        else:
            logger.warning("property - could not instantiate LLMClientHelper")
        return self._llmclient_helper

    @llmclient_helper.setter
    def llmclient_helper(self, value: Optional[LLMClientHelper]):
        """
        Set the helper, and copy its LLMClient, account, user and user profile to the view.

        :param value: The LLMClientHelper, or None. A helper without an LLMClient unsets :attr:`llmclient`.
        """
        self._llmclient_helper = value
        if self._llmclient_helper and self._llmclient_helper.llmclient:
            self._llmclient = self._llmclient_helper.llmclient
            self.account = self._llmclient_helper.account
            self.user = self._llmclient_helper.user
            self.user_profile = self._llmclient_helper.user_profile
            verbose_logger.debug("setter llmclient=%s", self.llmclient)
        else:
            self._llmclient = None
            verbose_logger.debug("setter llmclient is unset")

    def clean_url(self, url: str) -> str:
        """
        Return a url without its query string, and without a ``/config/`` at its end.

        :param url: The url.
        :returns: The base url of the LLMClient.
        """
        retval = clean_url(url)
        if retval.endswith("/config/"):
            retval = retval[:-8]
        return retval

    @property
    def full_config(self) -> bool:
        """
        Return whether the client receives the complete configuration.

        The complete configuration includes the LLMClient's every field, e.g. its owner's profile, the session's
        diagnostic histories, and the lists of plugins and extensions. It is returned when the LLMClient was found by
        its id or hashed id, i.e. by a workbench or platform api url, which checks that the user may read it, and to the
        cli. A deployed LLMClient's own host, which pages that embed Smarter Chat call, receives
        :func:`~smarter.apps.backoffice.prompt.contract.builders.public_config`.

        :returns: True for the complete configuration.
        """
        return self.resolved_by_id or self.include_diagnostics

    @property
    def verbose(self) -> bool:
        """
        Return whether the configuration includes its diagnostic parts, which the workbench's Console displays.

        They are the session's tool calls, the complete ``meta_data`` (``LLMClientHelper.to_json()``), and the lists of
        the LLMClient's plugins and extensions. They cost database queries and serialization, and the tool calls grow
        with the session, so a client asks for them with ``?verbose=true``
        (:data:`~smarter.apps.backoffice.prompt.contract.const.VERBOSE_PARAMETER`) only when it displays them. Only a
        client that receives the complete configuration (:attr:`full_config`) may ask for them, and the cli always
        receives them.

        :returns: True for the diagnostic parts.
        """
        return self.include_diagnostics or (self.resolved_by_id and self.verbose_requested)

    @property
    def new_session_requested(self) -> bool:
        """
        Return whether the request asks for a new chat session, as the chat's New chat button does.

        :returns: True if the request body's ``new_session`` is true.
        """
        data = self.data
        if not isinstance(data, dict):
            return False
        return data.get("new_session") is True

    def prompt_url(self, url_llmclient: Optional[str]) -> Optional[str]:
        """
        Return the url of the LLMClient's prompt api, on the host that served the configuration.

        A deployed LLMClient's host, or its custom domain, also serves its prompt api, at ``/prompt/``, so that a page
        that embeds Smarter Chat needs access to one host only. A workbench or platform api url keeps the platform's
        prompt api url.

        :param url_llmclient: The LLMClient's prompt api url on the platform, ``LLMClient.url_llmclient``.
        :returns: The prompt api url to return to the client.
        """
        if self.resolved_by_id or not self.smarter_request:
            return url_llmclient
        host = self.smarter_request.get_host()
        return SmarterValidator.urlify(f"{host}/prompt/", environment=smarter_settings.environment)

    def error_response(self, request: HttpRequest, error: PromptChatApiError) -> SmarterJournaledJsonErrorResponse:
        """
        Return the configuration api's error response, which has the same shape for every error.

        See :func:`~smarter.apps.backoffice.prompt.contract.builders.chat_error_response`.

        :param request: The request.
        :param error: The error.
        :returns: The error response, without a stack trace.
        """
        return chat_error_response(
            request,
            error,
            thing=SmarterJournalThings(SmarterJournalThings.PROMPT_CONFIG),
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT_CONFIG),
        )

    def chat_config(self) -> Optional[PromptChatApiConfig]:
        """
        Build the complete configuration, as the contract's model.

        :meth:`config` derives the response from it: the complete or the public configuration, in version 2 or 1 of the
        contract. The diagnostic parts are built only for a client that asks for them: see :attr:`verbose`.

        :returns: The configuration, or None without a session or an LLMClient helper.
        :raises pydantic.ValidationError: If the data breaks the contract.
        """
        # add llmclient_request_history and plugin_selector_history to history
        # these have to be added here due to circular import issues.
        if self.session is None:
            logger.error(
                "session is None. Cannot retrieve llmclient request history.",
            )
            return None
        if self.llmclient_helper is None:
            logger.error(
                "LLMClientHelper is None. Cannot retrieve llmclient request history.",
            )
            return None

        llmclient_serializer = (
            LLMClientConfigSerializer(self.llmclient, context={"request": self.smarter_request})
            if self.llmclient
            else None
        )

        # the plugins and extensions are counted. Their lists, which are constrained to a reasonable
        # number, since an llmclient may have hundreds of plugins, are diagnostic. See verbose.
        # counted once, and cached until the LLMClient's tools change. See get_cached_llmclient_tool_counts().
        tool_counts = get_cached_llmclient_tool_counts(self.llmclient.id)  # type: ignore[union-attr]
        llmclient_plugins_count = tool_counts.plugins
        llmclient_plugins: Union[QuerySet[LLMClientPlugin], list[LLMClientPlugin]] = (
            LLMClientPlugin.objects.filter(llmclient=self.llmclient).select_related("plugin_meta")
            # django-stubs doesn't know taggit's TaggableManager, which is untyped, as a relation.
            .prefetch_related("plugin_meta__tags").order_by("-pk")[:MAX_RETURNED_PLUGINS]  # type: ignore[misc]
            if self.verbose
            else []
        )

        llmclient_extensions_count = tool_counts.extensions
        llmclient_extensions: Union[QuerySet[LLMClientExtensions], list[LLMClientExtensions]] = (
            LLMClientExtensions.objects.filter(llmclient=self.llmclient)
            .select_related("extension", "extension__installed_version")
            .defer("extension__installed_version__archive")
            .order_by("extension__slug")[:MAX_RETURNED_PLUGINS]
            if self.verbose
            else []
        )

        llmclient = self.to_snake_case(llmclient_serializer.data) if llmclient_serializer else {}
        llmclient["url_llmclient"] = self.prompt_url(llmclient.get("url_llmclient"))
        llmclient["feedback"] = self.feedback_settings()
        llmclient["app_microphone"] = self.has_microphone()
        llmclient["app_attachments"] = self.takes_attachments()

        return PromptChatApiConfig(
            contract=CHAT_CONTRACT_V2,
            session_key=self.session.session_key,
            sandbox_mode=self.llmclient_helper.is_llmclient_sandbox_url,
            debug_mode=waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_REACTAPP_DEBUG_MODE),
            llmclient=PromptChatApiLLMClient(**llmclient),
            history=self.chat_history(),
            meta_data=self.meta_data(),
            plugins=PromptChatApiPluginList(
                meta_data=PromptChatApiListMetaData(
                    total_plugins=llmclient_plugins_count, plugins_returned=len(llmclient_plugins)
                ),
                plugins=[PromptChatApiLLMClientPlugin.from_model(plugin) for plugin in llmclient_plugins],
            ),
            extensions=PromptChatApiExtensionList(
                meta_data=PromptChatApiListMetaData(
                    total_extensions=llmclient_extensions_count, extensions_returned=len(llmclient_extensions)
                ),
                extensions=[PromptChatApiLLMClientExtension.from_model(link) for link in llmclient_extensions],
            ),
        )

    def has_microphone(self) -> bool:
        """
        Return whether the chat shows a microphone, whose recordings the transcription api turns into text.

        :returns: True if the LLMClient's manifest has ``spec.config.media.transcription``.
        """
        if self.llmclient is None:
            return False
        settings = self.llmclient.media_settings()
        if settings is None:
            return False
        return settings.transcription is not None

    def takes_attachments(self) -> bool:
        """
        Return whether the person can attach files, which the attachment api prepares for the LLM.

        :returns: True if the LLMClient's manifest has ``spec.config.media.attachments``.
        """
        if self.llmclient is None:
            return False
        settings = self.llmclient.media_settings()
        if settings is None:
            return False
        return settings.attachments is not None

    def feedback_settings(self) -> PromptChatApiFeedbackSettings:
        """
        Return how the chat asks people whether they like the LLM's messages, and whether it profiles them.

        :returns: The LLMClient's ``spec.config.feedback``, and whether it keeps anything about its visitors: its
            ``spec.config.profile`` or ``spec.config.memory``.
        """
        if self.llmclient is None:
            return PromptChatApiFeedbackSettings(buttons=False, swipe=False)
        return PromptChatApiFeedbackSettings(
            buttons=self.llmclient.feedback_buttons,
            swipe=self.llmclient.feedback_swipe,
            profile=self.llmclient.keeps_visitors,
        )

    def chat_feedback(self) -> list[PromptChatApiSmarterFeedback]:
        """
        Return the person's votes on the session's messages, which the chat displays.

        :returns: The votes, or none, without a query, if the LLMClient takes no feedback.
        """
        settings = self.feedback_settings()
        prompt = self.session.prompt if self.session is not None else None
        if prompt is None or not (settings.buttons or settings.swipe):
            return []
        votes = []
        for row in Feedback.objects.filter(prompt=prompt).order_by("id"):
            feedback = PromptChatApiFeedback(smarter_message_id=row.message_id, vote=row.vote)  # type: ignore[arg-type]
            vote = PromptChatApiSmarterFeedback(smarter_feedback=feedback)
            votes.append(vote)
        return votes

    def chat_content_choices(self, messages: list[SmarterThreadMessage]) -> list[PromptChatApiSmarterContentChoice]:
        """
        Return the questions of the session, with the person's answers.

        They are those that have options to pick from, which the LLM asked, and the steps of the session's Interview.

        :param messages: The session's thread, which says whether its last question still waits for an answer.
        :returns: The questions. The list is empty if there are none.
        """
        prompt = self.session.prompt if self.session is not None else None
        if prompt is None or self.llmclient is None:
            return []
        pending = {tool_call["id"] for tool_call in pending_tool_calls(messages)}
        waiting_step = self.waiting_interview_step(prompt)
        questions = []
        for row in ContentChoice.objects.filter(prompt=prompt).select_related("answer").order_by("id"):
            if row.experiment:
                # a side-by-side pair waits for the person's pick for as long as the session lasts.
                waiting = True
            elif row.interview_session_id is None:  # type: ignore[attr-defined]
                waiting = row.tool_call_id in pending
            else:
                waiting = row.pk == waiting_step
            choice = content_choice_from_model(row, waiting=waiting)
            questions.append(PromptChatApiSmarterContentChoice(smarter_content_choice=choice))
        return questions

    @staticmethod
    def waiting_interview_step(prompt: Prompt) -> Optional[int]:
        """
        Return the id of the Interview's step that waits for the person's answer in a session.

        :param prompt: The session.
        :returns: The id of its question, or None if the session's Interview isn't under way.
        """
        run = InterviewSession.objects.filter(prompt=prompt, status=InterviewSession.Statuses.IN_PROGRESS).first()
        if run is None:
            return None
        row = (
            ContentChoice.objects.filter(interview_session=run, step=run.current_step, answer__isnull=True)
            .order_by("-id")
            .first()
        )
        if row is None:
            return None
        return row.pk

    def chat_interview(self) -> Optional[PromptChatApiInterviewProgress]:
        """
        Return how far the person is through the LLMClient's Interview.

        :returns: The progress, or None if the session didn't start one.
        """
        prompt = self.session.prompt if self.session is not None else None
        if prompt is None:
            return None
        run = InterviewSession.objects.filter(prompt=prompt).select_related("interview").first()
        if run is None:
            return None
        return progress_of(run)

    def chat_approval(self) -> Optional[PromptChatApiToolConfirmation]:
        """
        Return the session's tool call that waits for an approver, so that a reloaded chat shows it.

        :returns: The call, or None if nothing waits for an approver.
        """
        prompt = self.session.prompt if self.session is not None else None
        if prompt is None:
            return None
        approval = pending_approval_of(prompt.pk)
        if approval is None:
            return None
        confirmation = confirmation_of(approval)
        return confirmation

    def chat_history(self) -> PromptChatApiHistory:
        """
        Return the chat session's history, from its rows.

        - ``chat_history``, the session's messages, which restore the chat thread, always.
        - ``feedback``, the person's likes and dislikes of them, always.
        - ``content_choices``, the questions with options that the LLM asked, and their answers, always.
        - ``approval``, the tool call that waits for an approver, if one does, always.
        - ``prompt_tool_call_history``, the session's tool calls, if :attr:`verbose`.
        - ``prompt_plugin_usage_history``, ``plugin_selector_history`` and ``llmclient_request_history`` for the cli
          only (:attr:`include_diagnostics`). Smarter Chat doesn't display them, and the requests, each of which holds
          the whole thread, grow with the square of the session's length.

        :returns: The history, empty without a session.
        """
        if self.session is None:
            return PromptChatApiHistory()
        # the messages are "prompt_history" in PromptHelper.
        chat_helper = self.session.chat_helper
        session_key = self.session.session_key
        messages = chat_helper.prompt_history if chat_helper is not None else []
        shown = []
        for message in messages or []:
            # the platform sent it, e.g. to have App Builder report what its team did: no person wrote it.
            if is_from_platform(message):  # type: ignore[arg-type]
                continue
            # a message with files shows what the person wrote, without the files' text.
            shown.append(displayed(message))
        if self.session.prompt is not None:
            # who works in the background on what the conversation asked for, e.g. App Builder's team.
            shown = with_run_notes(self.session.prompt.pk, shown)
        history = PromptChatApiHistory(
            chat_history=shown,  # type: ignore[arg-type]
            feedback=self.chat_feedback(),
            content_choices=self.chat_content_choices(messages or []),  # type: ignore[arg-type]
            interview=self.chat_interview(),
            approval=self.chat_approval(),
        )
        if self.verbose:
            history.prompt_tool_call_history = [
                PromptChatApiPromptToolCall.from_model(row)
                for row in (chat_helper.prompt_tool_call if chat_helper is not None else [])
            ]
        if self.include_diagnostics:
            history.prompt_plugin_usage_history = [
                PromptChatApiPromptPluginUsage.from_model(row)
                for row in (chat_helper.prompt_plugin_usage if chat_helper is not None else [])
            ]
            history.plugin_selector_history = [
                PromptChatApiPluginSelection.from_model(row)
                for row in PluginSelectorHistory.objects.filter(session_key=session_key).order_by("-id")
            ]
            history.llmclient_request_history = [
                PromptChatApiLLMClientRequest.from_model(row)
                for row in LLMClientRequests.objects.filter(session_key=session_key).order_by("-id")
            ]
        return history

    def meta_data(self) -> PromptChatApiMetaData:
        """
        Return the LLMClient's state.

        It is the complete ``LLMClientHelper.to_json()`` if :attr:`verbose`, and otherwise only the fields of
        :data:`~smarter.apps.backoffice.prompt.contract.const.PUBLIC_META_DATA_FIELDS` that the helper has, which are
        what Smarter Chat reads. ``to_json()`` serializes the LLMClient a second time, with its tools, and the request.

        :returns: The meta data, empty without an LLMClient helper.
        """
        helper = self.llmclient_helper
        if helper is None:
            return PromptChatApiMetaData()
        if self.verbose:
            return PromptChatApiMetaData(**self.to_snake_case(helper.to_json()))
        return PromptChatApiMetaData(
            ready=helper.ready,
            is_deployed=helper.is_deployed,
            is_custom_domain=helper.is_custom_domain,
            is_authentication_required=helper.is_authentication_required,
        )

    def config(self) -> SmarterDictType:
        """
        Return the configuration api's response body, in the form that the client receives.

        - The complete configuration, or
          :meth:`PromptChatApiConfig.public() <smarter.apps.backoffice.prompt.contract.models.PromptChatApiConfig.public>`
          unless :attr:`full_config`.
        - Version 2 of the contract to a client that asks for it, and to the cli (``legacy_keys=False``), or
          :meth:`PromptChatApiConfig.to_v1() <smarter.apps.backoffice.prompt.contract.models.PromptChatApiConfig.to_v1>`.

        :returns: ``{"data": <the configuration>}``, or ``{}`` without a session or LLMClient helper.
        :raises pydantic.ValidationError: If the configuration breaks the contract.
        """
        chat_config = self.chat_config()
        if chat_config is None:
            return {}
        if not self.full_config:
            chat_config = chat_config.public()
        if self.contract == CHAT_CONTRACT_V2 or not self.legacy_keys:
            data = chat_config.model_dump(mode="json", exclude_unset=True)
        else:
            # version 1, for older versions of the React app, which expect 'chatbot' instead of 'llmclient'.
            data = chat_config.to_v1().model_dump(mode="json", exclude_unset=True)
        retval = {"data": data}
        prompt_config_invoked.send(sender=self.__class__, instance=self, request=self.smarter_request, data=retval)
        return retval

    def dispatch(
        self, request: HttpRequest, *args, **kwargs
    ) -> Union[JsonResponse, HttpResponse, SmarterJournaledJsonErrorResponse]:
        """
        Handle a request, after checking its rate limit.

        The key of the chat session, which the request's log records carry, is set for the length of the request only.
        The rate limit is checked before anything else, because a throttled request must not create a chat session.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``hashed_id``, ``llmclient_id`` or ``name``.
        :returns: The configuration, or an error response.
        """
        # the chat session key that the request sets, for its log records, is the request's only. The
        # log context middleware restores it too, but this view also runs without it, e.g. in tests.
        scope = session_key_context.set(session_key_context.get())
        try:
            # before any of the work, e.g. creating a chat session's row, which a throttled request
            # must not do. super().dispatch() doesn't count the request again.
            throttled = self.throttle(request)
            if throttled is not None:
                return throttled
            return self.dispatch_config(request, *args, **kwargs)
        finally:
            session_key_context.reset(scope)

    def authorize(self, request: HttpRequest, llmclient: Optional[LLMClient]) -> Optional[EndUser]:
        """
        Check that the request's user may chat with the LLMClient, and find out who they are.

        :param request: The incoming HTTP request.
        :param llmclient: The LLMClient, or None if the request's url names none.
        :returns: The user of the application that embeds the chat, or None for an anonymous session.
        :raises PromptChatApiError: If the user may not chat with the LLMClient: the error response to return.
        """
        if llmclient is None:
            raise PromptChatApiNotFoundError("LLMClient not found.")
        if llmclient.is_hidden_from(get_resolved_user(request.user)):
            # a 404, as for an LLMClient that doesn't exist, so that a private or staff-only one can't be discovered.
            raise PromptChatApiNotFoundError("LLMClient not found.")
        is_platform_request = self.resolved_by_id or self.include_diagnostics
        if not is_platform_request and not llmclient.deployed:
            # a host that isn't a workbench or platform api url serves deployed LLMClients only.
            raise PromptChatApiNotFoundError("LLMClient not found.")
        end_user = authenticate_end_user(request, llmclient, is_platform_request=is_platform_request)
        return end_user

    def start_session(self, request: HttpRequest, llmclient: Optional[LLMClient]) -> SmarterPromptSession:
        """
        Start, or continue, the chat session of the request's user.

        :param request: The incoming HTTP request.
        :param llmclient: The LLMClient, or None if the request's url names none.
        :returns: The session.
        :raises PromptChatApiError: If the user may not chat with the LLMClient: the error response to return.
        """
        end_user = self.authorize(request, llmclient)
        session_key = self.session_key
        if self.new_session_requested:
            # whatever session the request's key, e.g. a cookie, names.
            session_key = self.generate_session_key()
        session = SmarterPromptSession(
            request,
            session_key=session_key,
            llmclient=llmclient,
            end_user=end_user.key if end_user else "",
            resume=not self.new_session_requested,
        )
        if session.prompt is not None:
            link_visitor(request, session.prompt)
        return session

    def dispatch_config(
        self, request: HttpRequest, *args, **kwargs
    ) -> Union[JsonResponse, HttpResponse, SmarterJournaledJsonErrorResponse]:
        """
        Find the LLMClient, start or continue the chat session, and handle the request, for :meth:`dispatch`.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``hashed_id``, ``llmclient_id`` or ``name``.
        :returns: The configuration, or an error response.
        """
        self.thing = SmarterJournalThings(SmarterJournalThings.PROMPT_CONFIG)
        self.command = SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT_CONFIG)
        self.contract = requested_contract(request)
        self.resolved_by_id = False
        self.verbose_requested = str(request.GET.get(VERBOSE_PARAMETER, "")).strip().lower() in VERBOSE_VALUES
        hashed_id = kwargs.pop("hashed_id", None)
        if hashed_id:
            llmclient_id = LLMClient.id_from_hashed_id(hashed_id)
        else:
            llmclient_id = kwargs.pop("llmclient_id", None)

        if llmclient_id is not None:
            not_found_response = self._resolve_llmclient_by_id(request, llmclient_id)
        else:
            not_found_response = self._resolve_llmclient_by_request(request, kwargs.get("name"))
        if not_found_response is not None:
            return not_found_response

        # Initialize the prompt session for this request. session_key is generated
        # and managed by the /config/ endpoint for the llmclient
        #
        # examples:
        # - https://customer-support.3141-5926-5359.api.example.com/workbench/config/?session_key=123456
        # - http://localhost:9357/api/v1/llm-clients/1556/prompt/config/?session_key=0733c7b3a33e7eb733c95f6d7fc88d671b6c957e6857a04d05b3f5905167116f
        #
        # The React app calls this endpoint at app initialization to get a
        # json dict that includes, among other pertinent info, this session_key
        # which uniquely identifies the device and the individual llmclient session
        # for the device.
        try:
            self.session = self.start_session(request, self.llmclient)
        except PromptChatApiError as e:
            return self.error_response(request, e)
        # a new chat's session key is created here, so the request's later log records carry it,
        # for the workbench's Console. dispatch() restores the log context after the request.
        if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS):
            session_key_context.set(valid_session_key(self.session.session_key))

        # "is not None", not truthiness: LLMClientHelper is a SmarterRequestMixin, whose __bool__ is its
        # readiness, so a helper that isn't ready would skip this check.
        if (
            self.llmclient_helper is not None
            and self.llmclient_helper.is_authentication_required
            and not is_authenticated_request(request)
        ):
            return self.error_response(
                request,
                PromptChatApiForbiddenError(
                    "Authentication failed. This LLMClient requires a Smarter api key, or a logged-in user."
                ),
            )

        verbose_logger.debug(
            "llmclient=%s - llmclient_helper=%s",
            self.llmclient,
            self.llmclient_helper,
        )

        # the session key is a credential for the chat, so only its masked form is logged.
        masked_session_key = mask_identifier(self.session.session_key) if self.session else "(Missing session)"
        verbose_logger.debug(
            "completed with llmclient=%s, session_key=%s",
            self.llmclient,
            masked_session_key,
        )
        return super().dispatch(request, *args, **kwargs)  # type: ignore[return-value]

    def _resolve_llmclient_by_id(
        self, request: HttpRequest, llmclient_id: int
    ) -> Optional[SmarterJournaledJsonErrorResponse]:
        """
        Set the view's LLMClient to the one with the id of a workbench or platform api url, if the user may read it.

        :param request: The incoming HTTP request.
        :param llmclient_id: The LLMClient's id, from the url.
        :returns: A 404 response if there is no such LLMClient, or the user may not read it; otherwise None.
        """
        try:
            self._llmclient = LLMClient.get_cached_object(pk=llmclient_id)
            # a 404 rather than a 403, so that the ids of other accounts' LLMClients can't be discovered.
            # A url with an id is a workbench or platform api url, which requires a user who may read it.
            user = get_resolved_user(request.user)
            if not self.is_authenticated:
                raise LLMClient.DoesNotExist(f"LLMClient {llmclient_id} is not readable by an anonymous user")
            if not LLMClient.objects.with_read_permission_for(user).filter(pk=llmclient_id).exists():  # type: ignore[arg-type]
                raise LLMClient.DoesNotExist(f"LLMClient {llmclient_id} is not readable by {user}")
            self.resolved_by_id = True
            self.llmclient_name = self._llmclient.name
            verbose_logger.debug(
                "set llmclient=%s from llmclient_id=%s",
                self._llmclient,
                llmclient_id,
            )
        except LLMClient.DoesNotExist:
            # the client's error, e.g. a chat still configured for a deleted LLMClient, not the platform's.
            # The journaled error response logs the 404 at WARNING.
            verbose_logger.info(
                "LLMClient with id=%s does not exist. Returning 404.",
                llmclient_id,
            )
            return self.error_response(request, PromptChatApiNotFoundError("LLMClient not found."))
        return None

    def _resolve_llmclient_by_request(
        self, request: HttpRequest, name: Optional[str]
    ) -> Optional[SmarterJournaledJsonErrorResponse]:
        """
        Set the view's LLMClient to the one that the request's host, or its url's name, names.

        :param request: The incoming HTTP request.
        :param name: The LLMClient's name, from the url, or None.
        :returns: A 404 response if there is no such LLMClient; otherwise None.
        """
        self.llmclient_name = name
        try:
            self._llmclient = get_cached_llmclient_by_request(request=request)
            if not self._llmclient:
                verbose_logger.debug(
                    "get_cached_llmclient_by_request() returned None. Attempting to instantiate LLMClientHelper with additional info",
                )
                self.llmclient_helper = LLMClientHelper(
                    request=self.smarter_request,
                    session_key=self.session_key,
                    # the url has no id: an LLMClient found by id doesn't reach this method.
                    llmclient_id=None,
                    name=self.llmclient_name,
                    account=self.account,
                    user=self.user,
                    user_profile=self.user_profile,
                )
        except LLMClient.DoesNotExist:
            return self.error_response(request, PromptChatApiNotFoundError("LLMClient not found."))
        return None

    def __str__(self) -> str:
        """
        Return the LLMClient's text, or the view's name without one.

        :returns: The text.
        """
        return str(self.llmclient) if self.llmclient else "PromptConfigView"

    # pylint: disable=unused-argument
    def post(
        self, request: HttpRequest, *args, **kwargs
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Return the configuration of the LLMClient's chat.

        :param request: The request, which :meth:`dispatch_config` has prepared.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The configuration, or an error response if it breaks the contract.
        """
        logger.debug("called")
        return self.config_response(request)

    def config_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Return the response to the client: the configuration, or an error if it breaks the contract.

        :param request: The request.
        :returns: The configuration, or an error response if it breaks the contract.
        """
        try:
            data = self.config()
        except ValidationError as e:
            # the exception's own text quotes the invalid values, which can be what a person wrote in the chat.
            problems = [(error["loc"], error["type"]) for error in e.errors()]
            logger.error("the configuration breaks the contract: %s", problems)
            return self.error_response(
                request, PromptChatApiInternalError("The LLMClient's configuration could not be built.")
            )
        return SmarterJournaledJsonResponse(
            request=request,
            data=data,
            thing=self.thing,
            command=self.command,
        )

    # pylint: disable=unused-argument
    def get(
        self, request: HttpRequest, *args, **kwargs
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse, HttpResponseNotAllowed]:
        """
        Return the configuration of the LLMClient's chat, if the platform allows a ``GET``.

        The ``ALLOW_API_GET`` waffle switch allows it, e.g. to open the url in a browser during development.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The configuration, or ``405 Method Not Allowed`` when the switch is off.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ALLOW_API_GET):
            # the client's error, not the platform's, and nothing an operator can act on: uptime monitors,
            # crawlers and browsers GET a deployed LLMClient's root all day, and Django's django.request
            # logger already records each 405 at WARNING. So it is INFO, not a second WARNING (#1275).
            logger.info(
                "GET %s refused: use POST, or turn on the %s switch.",
                request.path,
                waffle.SmarterWaffleSwitches.ALLOW_API_GET,
            )
            return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])
        logger.warning(
            "GET %s allowed by the %s switch: use POST.", request.path, waffle.SmarterWaffleSwitches.ALLOW_API_GET
        )
        return self.config_response(request)
