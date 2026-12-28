# pylint: disable=W0613
"""
The cli api's ``prompt`` command, ``/api/v1/cli/prompt/<name>/``: send a prompt to an LLMClient.

It is what ``smarter chat prompt --llmclient <name> --prompt "<text>"`` calls. A conversation continues from one command
to the next: the platform remembers, for a day, the session key of each combination of user, LLMClient and computer. The
cli identifies the computer with the ``uid`` query parameter, and starts a new conversation with ``new_session=true``.

- :class:`ApiV1CliPromptBaseApiView` finds the session key. The ``prompt/config`` command uses it too: see
  :mod:`~smarter.apps.backoffice.api.v1.cli.views.nonbrokered.prompt_config`.
- :class:`ApiV1CliPromptApiView` sends the prompt.
"""

import traceback
from http import HTTPStatus
from typing import Optional

from cache_results import lazy_cache as cache
from django.http import HttpRequest, JsonResponse
from django.test import RequestFactory
from django.views.decorators.csrf import csrf_exempt
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import ValidationError
from rest_framework.request import Request

from smarter.apps.backoffice.api.v1.cli.views.base import (
    APIV1CLIViewError,
    CliBaseApiView,
)
from smarter.apps.backoffice.prompt.contract.const import CHAT_CONTRACT_V1
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiMessage,
    PromptChatApiPromptRequest,
    PromptChatApiToolDecision,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.views.detailviews import PromptConfigView
from smarter.apps.core.journal.context import journal_resource
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.platform.api.token_authentication import (
    AUTHENTICATED_TOKEN_ATTRIBUTE,
)
from smarter.apps.frontoffice.llmclient.api.v1.views.default import (
    DefaultLLMClientApiView,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.utils import mask_identifier
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.enum import SAMMetadataKeys, SCLIResponseGet
from smarter.lib.openai.messages import assistant_message, system_message, user_message
from smarter.lib.typing import SmarterDictType

# for establishing a lifetime for prompt sessions. we create a session_key, then cache it
# and reuse it until it eventually expires.
CACHE_EXPIRATION = 24 * 60 * 60  # 24 hours
"""The number of seconds that a session key is remembered after its last use: 24 hours."""


logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.API_LOGGING])


class APIV1CLIChatViewError(APIV1CLIViewError):
    """A prompt command failed: its request is wrong, or the LLMClient didn't return a usable response."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter api v1 cli prompt error"


class ApiV1CliPromptBaseApiView(CliBaseApiView):
    """
    The base class of the ``prompt`` and ``prompt/config`` views: it finds the conversation that the request continues.

    :meth:`initial` looks up the session key that was cached for the user, the LLMClient and the computer (``uid``), and
    adds it to the request's body, for the view that handles the prompt.
    """

    _cache_key: Optional[str] = None
    _data: Optional[SmarterDictType] = None
    _name: Optional[str] = None
    _prompt: Optional[str] = None

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliPromptBaseApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def cache_key_parts(self) -> list[str]:
        """
        Add the LLMClient's name to the parts of the cache key, so that each LLMClient has a session of its own.

        The name is read from the url's ``name`` parameter (``prompt/<name>/`` and ``prompt/config/<name>/``)
        in ``self.kwargs``, which Django sets in ``setup()``, before :meth:`initial` sets :attr:`name`.

        :returns: The mixin's parts, then ``llmclient=<name>``.
        """
        parts = super().cache_key_parts()
        view_kwargs = getattr(self, "kwargs", None) or {}
        name = view_kwargs.get(SAMMetadataKeys.NAME.value)
        parts.append(f"llmclient={name}")
        return parts

    @property
    def prompt(self) -> Optional[str]:
        """
        Return the text that the user typed, from the request's body.

        :returns: The text. It is None for the ``prompt/config`` command, and empty for a request that only answers a
            tool call that waits for the user's :attr:`confirmation`.
        :raises APIV1CLIChatViewError: If the body has neither a prompt nor a confirmation.
        """
        if self.is_config:
            # config views are not expected to have a prompt
            return None
        if self._prompt is None:
            self._prompt = self.data.get("prompt", None) if isinstance(self.data, dict) else None
            if not self._prompt and self.confirmation is not None:
                # an answer to a tool call that waits continues the paused prompt, which has its message.
                self._prompt = ""
                return self._prompt
            if not self._prompt:
                keys = sorted(self.data) if isinstance(self.data, dict) else []
                raise APIV1CLIChatViewError(
                    f"Internal error. 'prompt' key is missing from the request body, whose keys are: {keys}"
                )
            logger.debug("found a prompt of %s characters", len(str(self._prompt)))
        return self._prompt

    @property
    def confirmation(self) -> Optional[PromptChatApiToolDecision]:
        """
        Return the user's answer to the tool call that the conversation's last prompt waits for, if the request has one.

        :returns: The decision, or None.
        :raises APIV1CLIChatViewError: If the request's ``confirmation`` is not a decision.
        """
        value = self.data.get("confirmation") if isinstance(self.data, dict) else None
        if value is None:
            return None
        try:
            decision = PromptChatApiToolDecision.model_validate(value)
        except ValidationError as e:
            raise APIV1CLIChatViewError(
                "The request's confirmation must have a toolCallId, and a decision of allow or deny."
            ) from e
        return decision

    @property
    def new_session(self) -> bool:
        """
        Return whether the request starts a new conversation, i.e. its ``new_session`` query parameter is ``true``.

        :returns: True for a new conversation.
        :raises APIV1CLIChatViewError: If the parameter is neither ``true`` nor ``false``.
        """
        if not self.params:
            return False
        if self.params.get("new_session", "false").lower() not in ["true", "false"]:
            bad_value = self.params.get("new_session")
            raise APIV1CLIChatViewError(
                f"Invalid value '{bad_value}' provided for url param new_session. Must be 'true' or 'false'."
            )
        return str(self.params.get("new_session", "false")).lower() == "true"

    @property
    def name(self) -> Optional[str]:
        """
        Return the name of the LLMClient, from the url.

        :returns: The name, or None before :meth:`initial` has run.
        """
        return self._name

    def validate(self):
        """Check the request, at the end of :meth:`initial`.

        This class checks nothing; a subclass may.
        """

    def initial(self, request: Request, *args, **kwargs):
        """
        Authenticate the request, and add the conversation's session key to its body.

        The session key is the one that was cached for the user, the LLMClient and the computer. If there is none, it is
        the request's own, or a new one. With ``new_session=true``, the cached key is deleted, and a new one is made.

        :param request: The request, as Django REST Framework wraps it.
        :param args: The url's positional arguments.
        :param kwargs: The url's named arguments: ``name``, the LLMClient's name.
        :raises APIV1CLIChatViewError: If the request has no ``uid`` parameter, or a prompt's body is empty.
        """
        super().initial(request, *args, **kwargs)
        self._name = kwargs.get(SAMMetadataKeys.NAME.value)
        logger.debug("prompt view name: %s", self.name)

        if not self.data and not self.is_config:
            raise APIV1CLIChatViewError(
                f"Internal error. Request body is empty. This is intended to be a json object with a 'prompt' key and an optional 'session_key' key. url: {self.url}"
            )

        if not self.uid:
            raise APIV1CLIChatViewError(
                f"Internal error. UID is missing. This is intended to be a unique identifier for the client, passed as a url param named 'uid'. url: {self.url}"
            )

        # if the new_session url parameter was passed and is set to True
        # then we will delete the cache_key and the session_key.
        if self.new_session:
            logger.debug(
                "new_session is True, resetting the session_key and deleting cache_key: %s",
                self.cache_key,
            )
            self._session_key = self.generate_session_key()
            cache.delete(self.required_cache_key)
            if waffle.switch_is_active(waffle.SmarterWaffleSwitches.CACHE_LOGGING):
                logger.debug("deleted cache_key: %s", self.cache_key)

        # 1.) attempt to retrieve a session_key from the cache. if we get a hit
        # then we will update the request body with the session_key
        # and pass it along to the PromptConfigView.
        session_key = cache.get(self.required_cache_key)
        if session_key is not None:
            logger.debug(
                "resetting session_key from %s to cached key: %s",
                mask_identifier(self.session_key),
                mask_identifier(session_key),
            )
            self._session_key = session_key

        # 3.) at this point we either have a session_key from the cache, or from the request body
        #     or from SmarterRequestMixin(). Otherwise, this will raise a SmarterValueError.
        if self.session_key:
            if waffle.switch_is_active(waffle.SmarterWaffleSwitches.CACHE_LOGGING):
                logger.debug(
                    "caching session_key for prompt config: %s",
                    mask_identifier(self.session_key),
                )
            if isinstance(self.data, dict):
                body_dict = self.data.copy()
                body_dict[SMARTER_CHAT_SESSION_KEY_NAME] = self.session_key
                new_body = json.dumps(body_dict)
            else:
                new_body = json.dumps({SMARTER_CHAT_SESSION_KEY_NAME: self.session_key})

            # pylint: disable=W0212
            request._body = new_body.encode("utf-8")

        self.validate()


class ApiV1CliPromptApiView(ApiV1CliPromptBaseApiView):
    """
    Send a prompt to an LLMClient, and return its answer.

    The view does in one request what a chat window does in two. It reads the LLMClient's prompt configuration, from
    :class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptConfigView`, which starts or resumes the
    conversation. It then posts the messages to the LLMClient's chat api,
    :class:`~smarter.apps.frontoffice.llmclient.api.v1.views.default.DefaultLLMClientApiView`, in this process. That
    sends a billable request to the LLM provider.

    The session key is cached for :data:`CACHE_EXPIRATION` seconds, from each use, so that the next command continues
    the conversation.
    """

    _chat: Optional[Prompt] = None
    _chat_config: SmarterDictType = {}
    _messages: Optional[list[ChatCompletionMessageParam]] = None

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliPromptApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    @property
    def chat_config(self) -> SmarterDictType:
        """
        Return the LLMClient's prompt configuration, which :meth:`handler` loads.

        :returns: The configuration, or an empty dictionary before it is loaded.
        """
        return self._chat_config

    @property
    def llmclient_config(self) -> SmarterDictType:
        """
        Return the part of the prompt configuration that describes the LLMClient.

        :returns: The LLMClient's fields, or an empty dictionary.
        """
        return self.chat_config.get("llmclient", {})

    @property
    def url_llmclient(self) -> Optional[str]:
        """
        Return the url of the LLMClient.

        :returns: The url, or None if the configuration has none.
        """
        return self.llmclient_config.get("url_llmclient", None)

    @property
    def chat(self) -> Optional[Prompt]:
        """
        Return the conversation of the session key.

        :attr:`prompt` is the text of the prompt.

        :returns: The :class:`~smarter.apps.backoffice.prompt.models.Prompt`, or None if the session key has none yet.
        """
        if self._chat:
            return self._chat
        if self.session_key:
            self._chat = Prompt.objects.filter(session_key=self.session_key).first()
        return self._chat

    @property
    def messages(self) -> Optional[list[ChatCompletionMessageParam]]:
        """
        Return the messages to send to the LLMClient, which end with the user's prompt.

        They are the messages of the request's body, if it has any, or else a new list. A new conversation always starts
        a new list.

        :returns: The messages.
        """
        if self._messages:
            return self._messages

        # the cli is forcing a new session, so disregard the prompt history
        # and create a new message list that includes the welcome message.
        if self.new_session:
            self._messages = self.new_message_list_factory()
        else:
            # try to get the messages from the prompt history, is it exists
            messages: Optional[list] = (
                self.data.get("messages")
                if isinstance(self.data, dict) and isinstance(self.data.get("messages"), list)
                else None
            )
            if messages:
                messages.append(user_message(self.prompt or ""))
                self._messages = messages
            else:
                # otherwise, create a new message list
                self._messages = self.new_message_list_factory()
        logger.debug("set to %s messages", len(self._messages))
        return self._messages

    def new_message_list_factory(self) -> list[ChatCompletionMessageParam]:
        """
        Start a new message list: the system role, a welcome message if configured, and the prompt.

        The system role is the LLMClient's ``default_system_role``, else the chat config's, else the
        platform default. The welcome message is added only when the LLMClient has both an
        ``app_welcome_message`` and ``app_example_prompts``, which it lists as bullet points.

        :returns: The messages, in OpenAI's ``role``/``content`` format.
        """
        logger.debug("called")

        system_dict: Optional[ChatCompletionSystemMessageParam] = None
        welcome_dict: Optional[ChatCompletionAssistantMessageParam] = None
        prompt_dict: Optional[ChatCompletionUserMessageParam] = None

        default_system_role: str = self.chat_config.get("default_system_role", smarter_settings.llm_default_system_role)
        system_role: str = self.llmclient_config.get("default_system_role", default_system_role)
        system_dict = system_message(system_role)
        welcome_message: Optional[str] = self.llmclient_config.get("app_welcome_message")
        example_prompts: Optional[list[str]] = self.llmclient_config.get("app_example_prompts")
        if example_prompts and welcome_message:
            app_assistant: str = self.llmclient_config.get("app_assistant", "an llmclient")
            bullet_lines = [f"    - {prompt}" for prompt in example_prompts]
            bullet_points = "\n".join(bullet_lines)
            bullet_points = "Following are some example prompts:\n\n" + bullet_points + "\n\n"
            intro = f"I'm {app_assistant}, how can I assist you today?"
            welcome_dict = assistant_message(f"{welcome_message}. {bullet_points}{intro}")

        prompt_dict = user_message(self.prompt or "")

        retval: list[ChatCompletionMessageParam] = [system_dict]
        if welcome_dict:
            retval.append(welcome_dict)
        retval.append(prompt_dict)

        logger.debug("created a list of %s messages", len(retval))
        return retval

    def chat_request_body_factory(self) -> SmarterDictType:
        """
        Build the body of the request to the LLMClient's chat API.

        :returns: The session key and :attr:`messages`.
        """
        messages = []
        for message in self.messages or []:
            messages.append(PromptChatApiMessage.model_validate(message))
        request = PromptChatApiPromptRequest(
            session_key=self.session_key, messages=messages, confirmation=self.confirmation
        )
        retval = request.model_dump(exclude_none=True)
        logger.debug("created a request body with %s messages", len(messages))
        return retval

    def chat_request_factory(self, request_body: SmarterDictType) -> HttpRequest:
        """
        Create the request to the LLMClient's chat api.

        It has the user, the session and the headers of the cli's own request. It also has the API key that
        authenticated that request, so that the prompt is charged to the key, and the key's budgets apply.

        :param request_body: The body, from :meth:`chat_request_body_factory`.
        :returns: The request.
        :raises SmarterConfigurationError: If the cli's request has no url, or the body isn't a dictionary.
        """
        if self.parsed_url is None:
            raise SmarterConfigurationError(
                f"Internal error. The parsed_url is None. This should never happen. url: {self.url}"
            )
        if not isinstance(request_body, dict):
            raise SmarterConfigurationError(
                f"Internal error. The request_body must be a dict, got {type(request_body)}. url: {self.url}"
            )
        factory = RequestFactory()
        new_request = factory.post(self.parsed_url.path, data=request_body, content_type="application/json")
        new_request.META = self.request.META.copy()
        new_request.META["HTTP_HOST"] = self.parsed_url.hostname
        new_request.META["SERVER_PORT"] = self.parsed_url.port
        new_request.META["QUERY_STRING"] = ""
        # The copy deliberately has a None user and session when the request has none, which
        # Django's stubs don't allow: downstream code tests them for truthiness.
        new_request.user = self.request.user if self.request and self.request.user else None  # type: ignore[union-attr, assignment]
        new_request.session = self.request.session if self.request and hasattr(self.request, "session") else None  # type: ignore[union-attr, assignment]
        # the Smarter API key that authenticated the cli's request, so that the LLMClient charges the prompt to it,
        # and its budgets apply, as they do to a prompt sent to the LLMClient's own chat api.
        django_request = getattr(self.request, "_request", self.request)
        authenticated = getattr(django_request, AUTHENTICATED_TOKEN_ATTRIBUTE, None)
        if authenticated is not None:
            setattr(new_request, AUTHENTICATED_TOKEN_ATTRIBUTE, authenticated)

        return new_request

    @staticmethod
    def prompt_error_message(chat_response: SmarterDictType) -> str:
        """
        Return the error message of a prompt that failed, e.g. the LLM provider's.

        :param chat_response: The chat api's response, decoded from JSON.
        :returns: The message, or one that gives the response's status, if it has no message.
        """
        response_data = chat_response.get(SmarterJournalApiResponseKeys.DATA) or {}
        body = response_data.get("body") if isinstance(response_data, dict) else None
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except json.JSONDecodeError:
                return body
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        return f"The prompt failed with status {response_data.get('statusCode', 'unknown')}."

    def _get_chat_config_response(self, request, name: str) -> JsonResponse:
        """
        Fetch the LLMClient's prompt config, which starts or resumes the chat session.

        :param request: The cli's request.
        :param name: The LLMClient's name.
        :returns: The prompt config view's response.
        :raises APIV1CLIChatViewError: when the prompt config view does not return JSON, or fails.
        """
        chat_config: JsonResponse = PromptConfigView.as_view(legacy_keys=False, include_diagnostics=True)(request, name=name, session_key=self.session_key)  # type: ignore[return-value]
        if not isinstance(chat_config, JsonResponse):
            raise APIV1CLIChatViewError(
                f"Internal error. Prompt config view did not return a JsonResponse. chat_config: {chat_config}"
            )
        if chat_config.status_code != 200:  # type: ignore[union-attr]
            raise APIV1CLIChatViewError(
                f"Internal error. Failed to get prompt config for llmclient: {name} {chat_config.content.decode('utf-8', errors='replace')}"
            )
        logger.debug("2. received the chat config of %s", name)
        return chat_config

    def _load_chat_config(self, chat_config: JsonResponse) -> None:
        """
        Set :attr:`chat_config` from the prompt config's response, and cache the session key it holds.

        :param chat_config: The prompt config view's response.
        :raises APIV1CLIViewError: when the response's content is missing or not JSON.
        """
        try:
            # bootstrap our prompt session configuration
            chat_config_content = chat_config.content
            if chat_config_content is None:
                raise APIV1CLIViewError(
                    f"Internal error. Prompt config 'content' is None. This should never happen. chat_config: {chat_config}"
                )
            if isinstance(chat_config_content, bytes):
                chat_config_text = chat_config_content.decode("utf-8")
            else:
                # content that is not bytes, which json.loads() refuses with the TypeError handled below.
                chat_config_text = chat_config_content
            chat_config_body: SmarterDictType = json.loads(chat_config_text)
            self._chat_config = chat_config_body.get(SCLIResponseGet.DATA.value, {})
            session_key = self.chat_config.get(SMARTER_CHAT_SESSION_KEY_NAME)
            if session_key is not None:
                self._session_key = session_key
                logger.debug(
                    "initialized session_key from chat_config: %s",
                    mask_identifier(self.session_key),
                )
            cache.set(key=self.required_cache_key, value=self.session_key, timeout=CACHE_EXPIRATION)
            if waffle.switch_is_active(waffle.SmarterWaffleSwitches.CACHE_LOGGING):
                logger.debug(
                    "caching session_key for prompt config: %s",
                    mask_identifier(self.session_key),
                )
        except json.JSONDecodeError as e:
            raise APIV1CLIViewError(
                f"Misconfigured. Failed to cache session key for prompt config: {chat_config}"
            ) from e
        except TypeError as e:
            raise APIV1CLIViewError(f"Internal error. Prompt config 'content' is missing: {chat_config}") from e

    @staticmethod
    def _get_response_body(chat_response: SmarterDictType, response_data: Optional[SmarterDictType]) -> str:
        """
        Return the body of a successful chat response.

        :param chat_response: The chat API's response, decoded from JSON.
        :param response_data: The response's ``data``.
        :returns: The response's body, JSON text.
        :raises APIV1CLIChatViewError: when the response has no ``data``, or its ``data`` has no body.
        """
        if not response_data:
            raise APIV1CLIChatViewError(
                f"Internal error. The prompt's response has no data. Its keys are: {sorted(chat_response)}"
            )

        response_body = response_data.get("body")
        if not response_body:
            # an internal error might have occurred, so look for an error key
            response_error = response_data.get("error")
            if response_error:
                raise APIV1CLIChatViewError(f"Prompt response error: {response_error}")
            raise APIV1CLIChatViewError(
                f"Internal error. The prompt's response has no body. Its data's keys are: {sorted(response_data)}"
            )
        return response_body

    def handler(self, request, name, *args, **kwargs):
        """
        Send the cli's prompt to an LLMClient, and return its response.

        Fetches the LLMClient's prompt config, which starts or resumes the chat session, and caches
        its session key. Then posts the messages to the LLMClient's chat API with an internal
        request, which sends a billable request to the LLM provider.

        :param request: The cli's request.
        :param name: The LLMClient's name.
        :returns: The request body and the chat response, whose body is decoded from JSON; or an
            error response with the provider's status when the prompt fails, or ``500`` when the
            response has no body.
        :raises APIV1CLIChatViewError: when the prompt config or chat views do not return JSON, or the
            prompt config fails.
        :raises APIV1CLIViewError: when the prompt config's content is missing or not JSON.
        """
        # get the prompt configuration for the LLMClient (name)
        logger.debug(
            "1. name: %s session_key: %s, new session: %s",
            name,
            mask_identifier(self.session_key),
            self.new_session,
        )

        chat_config = self._get_chat_config_response(request, name)
        self._load_chat_config(chat_config)

        logger.debug("3. the chat config's keys: %s", sorted(self.chat_config))

        # create a Smarter llmclient request body
        request_body = self.chat_request_body_factory()

        # create a Smarter llmclient request and prompt the llmclient
        chat_request = self.chat_request_factory(request_body=request_body)
        chat_response = DefaultLLMClientApiView.as_view(include_diagnostics=True, forced_contract=CHAT_CONTRACT_V1)(
            request=chat_request, name=name
        )
        if not isinstance(chat_response, JsonResponse):
            raise APIV1CLIChatViewError(
                f"Internal error. Prompt response is not a JsonResponse. chat_response: {chat_response}"
            )
        chat_status = chat_response.status_code
        chat_response = json.loads(chat_response.content)
        if chat_status != HTTPStatus.OK.value:
            # e.g. the LLM provider's error response, whose status and message are returned as is.
            return SmarterJournaledJsonErrorResponse(
                request=request,
                e=APIV1CLIChatViewError(self.prompt_error_message(chat_response)),
                thing=SmarterJournalThings(SmarterJournalThings.PROMPT),
                command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
                status=chat_status,
                description=self.prompt_error_message(chat_response),
            )

        response_data = chat_response.get(SmarterJournalApiResponseKeys.DATA)
        logger.debug("4. received the LLMClient's response, with status %s", chat_status)
        try:
            response_body = self._get_response_body(chat_response, response_data)
        except APIV1CLIChatViewError as e:
            return SmarterJournaledJsonErrorResponse(
                request=request,
                e=e,
                thing=SmarterJournalThings(SmarterJournalThings.PROMPT),
                command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
                stack_trace=traceback.format_exc(),
            )

        # unescape the prompt response body so that it looks
        # normal from the cli command line.
        body_dict = json.loads(response_body)
        chat_response[SmarterJournalApiResponseKeys.DATA]["body"] = body_dict

        data = {SmarterJournalApiResponseKeys.DATA: {"request": request_body, "response": chat_response}}
        logger.debug("5. returning the response of %s", name)
        return SmarterJournaledJsonResponse(
            request=request,
            data=data,
            thing=SmarterJournalThings(SmarterJournalThings.PROMPT),
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
        )

    def validate(self):
        """
        Check the request's body: it has a prompt, its messages are a list, and its session key is valid.

        The messages need not be complete: the LLMClient adds the system message if it is missing.

        .. code-block:: json

            {
              "prompt": "What is the capital of France?",
              "messages": [
                {"role": "user", "content": "Hello"}
              ]
            }

        :raises APIV1CLIChatViewError: If the prompt is missing, or the messages aren't a list.
        :raises SmarterValueError: If the session key is not valid.
        """
        super().validate()
        if not self.prompt and not self.is_config:
            raise APIV1CLIChatViewError("Internal error. 'prompt' key is missing from the request body.")
        messages = self.data.get("messages", None) if isinstance(self.data, dict) else None
        if messages:
            try:
                messages = messages if isinstance(messages, list) else json.loads(messages)
            except json.JSONDecodeError as e:
                raise APIV1CLIChatViewError(f"Internal error. Failed to decode messages: {messages}") from e
            if not isinstance(messages, list):
                raise APIV1CLIChatViewError(f"Internal error. Messages must be a list: {messages}")
        session_key = self.data.get(SMARTER_CHAT_SESSION_KEY_NAME, None) if isinstance(self.data, dict) else None

        if session_key:
            SmarterValidator.validate_session_key(session_key=session_key)

    # pylint: disable=too-many-locals
    @csrf_exempt
    def post(self, request, name, *args, **kwargs):
        """
        Send a prompt to an LLMClient, and return its chat completion.

        Non-brokered.

        Chats are sticky: the platform caches the session's key under the client's ``uid`` query
        parameter, so that the next prompt continues the chat, unless ``new_session`` is true. The
        request and response are the ``prompt`` operation of the Smarter api's OpenAPI document.

        :param request: The request, whose json body has the ``prompt``.
        :param name: The LLMClient's name.
        :returns: The journaled json response.
        """

        # validate the llmclient name, as this is the next most likely point of failure
        try:
            llmclient = LLMClient.objects.filter(name=name).with_read_permission_for(self.request.user).first()  # type: ignore
            if llmclient is None:
                raise LLMClient.DoesNotExist()
        except LLMClient.DoesNotExist as e:
            return SmarterJournaledJsonErrorResponse(
                request=request,
                e=e,
                thing=SmarterJournalThings(SmarterJournalThings.PROMPT),
                command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
                status=HTTPStatus.NOT_FOUND,
                stack_trace=traceback.format_exc(),
                description=f"{self.formatted_class_name}.post() LLMClient {name} not found for account {self.account}",
            )

        # the cli's journal entries of the prompt name the LLMClient, for the cli's usage reports. The LLMClient's
        # own entry of the prompt, which its reports count, is journaled by its chat api inside this one.
        with journal_resource(llmclient.record_locator):
            # pylint: disable=W0718
            try:
                response = self.handler(request, name, *args, **kwargs)
                return response
            except Exception as e:
                return SmarterJournaledJsonErrorResponse(
                    request=request,
                    e=e,
                    thing=SmarterJournalThings(SmarterJournalThings.PROMPT),
                    command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
                    status=HTTPStatus.INTERNAL_SERVER_ERROR,
                    stack_trace=traceback.format_exc(),
                )
