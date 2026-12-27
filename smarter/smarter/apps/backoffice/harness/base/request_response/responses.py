"""
Handle each response that the LLM returns to a prompt's request.

Each response is charged (:mod:`~smarter.apps.backoffice.harness.base.charges`),
added to the thread, and recorded for the journal and the ``chat_response`` signal
(:meth:`ResponsesMixin.handle_response`). A provider's error is added to the thread as a Smarter error, which the chat
displays.
"""

import ast
import re
import traceback
from typing import Optional

from openai.types.chat.chat_completion import ChatCompletion
from openai.types.chat.chat_completion_message import ChatCompletionMessage

from smarter.apps.backoffice.harness.base.compaction.mixin import (
    CompactionMixin,
)
from smarter.apps.backoffice.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.harness.signals import chat_response
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    with_usage,
)
from smarter.apps.core.account.models import (
    ChargeTypes,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import (
    SmarterConfigurationError,
    SmarterIlligalInvocationError,
    SmarterValueError,
)
from smarter.lib import json, logging
from smarter.lib.openai.messages import assistant_message_of
from smarter.lib.typing import SmarterDictType

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ResponsesMixin(CompactionMixin):
    """
    Charges and records each response that the LLM returns, and adds it to the thread.

    :meth:`handle_response` charges a response and sends the ``chat_response`` signal, and
    :meth:`append_openai_response` adds its message to the thread. :meth:`append_openai_error_response` adds an error in
    place of an answer.
    """

    def append_openai_response(self, response: ChatCompletion) -> None:
        """
        Add the message of the LLM's response to the thread.

        The message keeps the size of the request that produced it, from which later requests estimate their tokens. A
        message that calls tools also keeps its token counts, because a call that the person must allow runs in a later
        prompt.

        :param response: The LLM's response.
        :raises SmarterConfigurationError: If the response's message is not a ``ChatCompletionMessage``.
        """
        logger.debug("called.")
        response_message = response.choices[0].message
        if not isinstance(response_message, ChatCompletionMessage):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: response_message is not of the expected type ChatCompletionMessage. Received response of type {type(response_message)}. Response: {response.model_dump_json()}"
            )
        message: SmarterThreadMessage = assistant_message_of(response_message)
        # the size of the request that wrote it, from which later requests learn how long a token is.
        message = self.with_measured_context(message, response)
        # a tool that the person must allow runs in a later request, which charges it with these counts.
        if response_message.tool_calls and response.usage is not None:
            message = with_usage(message, response.usage)
        self.append_message(message)

    def append_openai_error_response(self, response: ChatCompletion, e: Optional[Exception] = None) -> None:
        """
        Add a provider's error to the thread, as a message that the chat displays in place of an answer.

        If the error's text contains the provider's error object, only its message is shown. On a platform in debug
        mode, a note with the stack trace is added too, which the chat displays in sandbox mode only.

        :param response: A response whose message is the error's text.
        :param e: The exception that the provider's client raised, whose class the note names.
        :raises SmarterConfigurationError: If the response's message is not a ``ChatCompletionMessage``.
        """

        def extract_json_objects(text) -> Optional[SmarterDictType]:
            """
            Return the first Python or JSON object in an error's text, if there is one.

            A provider's client raises an exception whose text contains the error object, e.g.
            ``Error code: 404 - {'error': {'message': 'The model does not exist.'}}``.

            :param text: The exception's text.
            :returns: The object, or None if the text contains none that can be read.
            """

            candidates = re.findall(r"{.*}", text, re.DOTALL)
            for candidate in candidates:
                try:
                    logger.debug(
                        "trying ast to parse candidate: %s",
                        candidate,
                    )
                    obj = ast.literal_eval(candidate)
                    json.dumps(obj)  # validate the json
                    return obj
                # pylint: disable=broad-except
                except Exception:
                    logger.debug(
                        "ast failed to parse candidate: %s",
                        candidate,
                    )
                    continue
            return None

        logger.debug("called.")
        response_message = response.choices[0].message
        if not isinstance(response_message, ChatCompletionMessage):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: response_message is not of the expected type ChatCompletionMessage. Received response of type {type(response_message)}. Response: {response.model_dump_json()}"
            )
        content = str(response_message.content)
        details = content
        json_objects = extract_json_objects(content)
        if json_objects:
            # create a more nicely formatted message.
            details = f"{self.base_url} raised the following {e.__class__.__name__} exception: {json.dumps(json_objects, indent=4)}"
            provider_message = self.provider_error_text(json_objects)
            if provider_message:
                content = f"The LLM provider rejected the request: {provider_message}"
            else:
                content = details

        # The chat displays smarter_error messages in production mode too, so this one is only
        # the error. The stack trace is in the server's log, and in a debug_mode platform's
        # smarter message, which the chat displays in sandbox mode only.
        self.append_error(content)
        if smarter_settings.debug_mode:
            stack_trace = traceback.format_exc()
            details = details + f"\n\nPython Stack trace:\n--------------------\n{stack_trace}"
            self.append_note(details)

    @staticmethod
    def provider_error_text(error_object: SmarterDictType) -> Optional[str]:
        """
        Return the message of an LLM provider's error object.

        :param error_object: The error object, e.g. ``{"error": {"message": "The model does not exist."}}``.
        :returns: The error's message, or None if it has none.
        """
        error = error_object.get("error")
        if not isinstance(error, dict):
            return None
        message = error.get("message")
        if not isinstance(message, str):
            return None
        if not message:
            return None
        return message

    def provider_record_locator(self) -> str:
        """
        Return the record locator of the prompt's Provider, to which its tokens are charged.

        :returns: The record locator.
        :raises SmarterValueError: If the harness has no Provider.
        """
        if self.provider is None:
            raise SmarterValueError(f"{self.formatted_class_name}: provider is required to insert a charge.")
        return self.provider.record_locator

    def handle_response(self) -> None:
        """
        Charge the current request's response, record it, and send the ``chat_response`` signal.

        The tokens are charged to the Provider, the LLMClient and the user who pays, and a note states them. The
        response is kept with its request, from which the prompt's final response and its journal entry are made.

        :raises SmarterValueError: If the response, its token counts or the prompt is missing.
        :raises SmarterIlligalInvocationError: If the response that is to be recorded is missing.
        """
        logger.debug("iteration: %s", self.iteration)

        response = self.second_response if self.iteration >= 2 else self.first_response
        if not response:
            raise SmarterValueError(
                f"{self.formatted_class_name}.handle_response(): response is required for iteration {self.iteration}, but was not set."
            )
        if not response.usage:
            raise SmarterValueError(
                f"{self.formatted_class_name}.handle_response(): response.usage is required for iteration {self.iteration}, but was not set."
            )
        self.prompt_tokens = response.usage.prompt_tokens
        self.completion_tokens = response.usage.completion_tokens
        self.total_tokens = response.usage.total_tokens
        self.reference = response.system_fingerprint

        if self.prompt is None:
            raise SmarterValueError(
                f"{self.formatted_class_name}.handle_response(): prompt is required for iteration {self.iteration}, but was not set."
            )
        resource_locators = [self.provider_record_locator(), self.prompt.llmclient.record_locator]
        self._create_charge_by_type(resource_locators, ChargeTypes.PROMPT_COMPLETION.value)
        self.append_note(
            f"{self.provider_name} prompt charges: {self.prompt_tokens} prompt tokens, {self.completion_tokens} completion tokens = {self.total_tokens} total tokens charged.",
        )

        self._store_iteration_response()
        serialized_request, serialized_response = self._serialized_iteration()

        chat_response.send(
            sender=self.harness,
            prompt=self.prompt,
            iteration=self.iteration,
            request=serialized_request,
            response=serialized_response,
            messages=self.messages,
        )

    def _store_iteration_response(self) -> None:
        """
        Store the current iteration's response, as JSON, in its iteration's dictionary.

        :raises SmarterIlligalInvocationError: If the iteration's response is not set.
        :raises SmarterValueError: If the second iteration's dictionary is not a dictionary.
        """
        if self.iteration == 1:
            if not self.first_response:
                raise SmarterIlligalInvocationError(
                    f"{self.formatted_class_name}.handle_response(): first_response is required for iteration 1, but was not set."
                )
            self.first_iteration[_InternalKeys.RESPONSE_KEY] = json.loads(self.first_response.model_dump_json())
        if self.iteration >= 2:
            if not self.second_response:
                raise SmarterIlligalInvocationError(
                    f"{self.formatted_class_name}.handle_response(): second_response is required for iteration 2, but was not set."
                )
            if not isinstance(self.second_iteration, dict):
                raise SmarterValueError(
                    f"{self.formatted_class_name}.handle_response(): second_iteration must be a dictionary, got {type(self.second_iteration)}"
                )
            self.second_iteration[_InternalKeys.RESPONSE_KEY] = json.loads(self.second_response.model_dump_json())

    def _serialized_iteration(self) -> tuple[Optional[SmarterDictType], Optional[SmarterDictType]]:
        """
        Return the current iteration's request and response, as the chat_response signal sends them.

        :returns: The request and the response, or (None, None) after the first iteration when there is no
            second iteration.
        """
        if self.iteration == 1:
            serialized_request = self.first_iteration[_InternalKeys.REQUEST_KEY]
            serialized_response = self.first_iteration[_InternalKeys.RESPONSE_KEY]
            return serialized_request, serialized_response
        if self.second_iteration:
            serialized_request = self.second_iteration[_InternalKeys.REQUEST_KEY]
            serialized_response = self.second_iteration[_InternalKeys.RESPONSE_KEY]
            return serialized_request, serialized_response
        return None, None


__all__ = ["ResponsesMixin"]
