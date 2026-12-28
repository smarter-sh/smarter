# pylint: disable=W0613,C0115,R0913,W0718
"""
The verification of a Provider's model: requests that prove what the model claims that it can do.

A :class:`~smarter.apps.backoffice.provider.models.ProviderModel` claims its capabilities with its ``supports_*``
fields, e.g. ``supports_tools``. :func:`verify_provider_model` runs one check for each claim, in a Celery task
(:mod:`smarter.apps.backoffice.provider.tasks.verify`), and activates a model that passes them all or deactivates one
that fails any. :data:`_MODEL_CHECKS` pairs each field with its check, e.g. :func:`verify_model_tools`.

Most checks send the Provider one small request, which its vendor bills, and :func:`charge_verification` records the
cost of a chat completion. Each check records its result as a
:class:`~smarter.apps.backoffice.provider.models.ProviderModelVerification`, and is skipped while its last success is
still valid.

An error is evidence only when it is about the model:

- a rejection of the request, e.g. a 404 for a retired model, fails the check;
- an error of the account or of the vendor, e.g. an invalid key, no credit, a rate limit or an outage, would fail every
  model, so it is inconclusive: :func:`raise_if_inconclusive` stops the verification, and the model stays as it was.

A vendor's error text is never logged, since it can hold account ids and email addresses:
:func:`describe_provider_error` reduces it to its status and codes.
"""

import io
import re
import wave
from typing import Callable, Optional

import openai
from openai import APIConnectionError, APIStatusError
from openai.types.chat import (
    ChatCompletionContentPartImageParam,
    ChatCompletionFunctionToolParam,
)
from openai.types.chat.chat_completion_content_part_image_param import ImageURL
from openai.types.shared_params import FunctionDefinition

from smarter.apps.backoffice.provider.egress import configure_openai_module
from smarter.apps.backoffice.provider.models import (
    ProviderModel,
    ProviderModelVerificationTypes,
)
from smarter.apps.backoffice.provider.pricing import priced_provider_name
from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
    OPENAI_CHAT_COMPLETIONS,
    ProviderRejection,
    build_provider_api,
)
from smarter.apps.backoffice.provider.signals import (
    model_verification_failure,
    model_verification_success,
)
from smarter.apps.backoffice.provider.utils import (
    get_model_verification_for_type,
    set_model_verification,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.account.tasks.queue import queue_create_charge
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.openai.messages import (
    text_part,
    user_message,
)
from smarter.lib.typing import SmarterDictType


def should_log(level):
    """
    Return whether this module logs: while the PROVIDER_LOGGING or PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROVIDER_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.PLUGIN_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


VERIFICATION_MAX_COMPLETION_TOKENS = 1024
"""
The completion budget of the checks that read the model's answer.

Reasoning models spend their budget on reasoning tokens first, and return no text at all when it
runs out, so a budget of a few tokens fails them.
"""

INCONCLUSIVE_STATUS_CODES = (401, 402, 408, 429)
"""Provider http status codes, besides 5xx, that describe the account or the provider rather than the model."""

BILLING_ERROR_MARKERS = ("credit balance", "billing", "insufficient_quota", "exceeded your current quota")
"""Text of a provider error that blames the account's credit or quota, whatever its status code."""

ACCOUNT_POLICY_ERROR_MARKERS = ("third_party_data_sharing_blocked",)
"""
Error codes of a provider error that blames a setting of the account, not the model, whatever its status code.

Together AI, for example, answers a 403 ``third_party_data_sharing_blocked`` for a model that it serves through
a third party until the organization enables third-party data sharing. The model works once the setting is on.
"""


PROVIDER_ERROR_TOKEN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
"""
The form of a provider error's ``type`` or ``code`` that is safe to log, e.g. ``rate_limit_exceeded``.

It is one word of at most 64 letters, digits, underscores, periods and hyphens. :func:`describe_provider_error` leaves
out anything else, which may be free text.
"""


def provider_error_token(value: object) -> Optional[str]:
    """
    A provider error's ``type`` or ``code``, if it is a short token.

    :param value: The value that the provider sent, of any type.
    :returns: The token, or None for a missing value or one that may be free text.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str):
        return None
    if not PROVIDER_ERROR_TOKEN.match(value):
        return None
    return value


def describe_provider_error(error: Exception) -> str:
    """
    Describe a check's error for the log, without anything that the provider wrote.

    A provider's error body is free text that a third party controls: Cohere's 429, for example, ends with
    an email address, and other providers add request, organization or project ids. Smarter's log is shown
    to users in DEBUG mode, so it gets only the http status and the body's ``type`` and ``code``, when they
    are short tokens, or the exception's class for an error without a status (#1298).

    :param error: The exception that a check's call to the provider raised.
    :returns: e.g. ``"429 RateLimitError (code=429)"``, ``"404 NotFoundError (type=not_found_error)"`` or
        ``"APIConnectionError"``.
    """
    class_name = type(error).__name__
    if isinstance(error, ProviderCheckRejectedError):
        # the rejection's message is the provider's free text, so only its status is described.
        return f"{error.rejection.status_code} {class_name}"
    if not isinstance(error, APIStatusError):
        return class_name
    details = []
    error_type = provider_error_token(getattr(error, "type", None))
    if error_type:
        details.append(f"type={error_type}")
    error_code = provider_error_token(getattr(error, "code", None))
    if error_code:
        details.append(f"code={error_code}")
    description = f"{error.status_code} {class_name}"
    if details:
        description = f"{description} ({', '.join(details)})"
    return description


class ProviderCheckRejectedError(Exception):
    """
    A check's request that a Provider's api rejected or failed, for an api other than OpenAI's.

    The checks were written for the ``openai`` package's errors. A Provider that speaks another api, e.g.
    Anthropic's Messages, raises its own SDK's errors, which its
    :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi` describes as a
    :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderRejection`.
    :func:`create_chat_completion` raises this exception with it, so that :func:`raise_if_inconclusive`,
    :func:`log_check_failure` and :func:`describe_provider_error` treat every api's errors alike.

    :param rejection: The api's description of the error.
    """

    def __init__(self, rejection: ProviderRejection):
        super().__init__(rejection.message)
        self.rejection = rejection


class ProviderModelVerificationInconclusiveError(Exception):
    """
    Raised by a check when its provider's error says nothing about the model.

    An invalid api key, an account without credit, a rate limit, a provider outage or a network error
    makes every model of the provider fail, working or not. :func:`verify_provider_model` catches it,
    and leaves the model's verifications and its ``is_active`` as they were.
    """


def raise_if_inconclusive(error: Exception) -> None:
    """
    Raise an exception if an error is about the account or the provider, rather than the model.

    Anthropic, for example, reports an account without credit as a 400 ``invalid_request_error``, so the error's text is
    checked as well as its status code.

    :param error: The exception that a check's call to the provider raised.
    :raises ProviderModelVerificationInconclusiveError: if the error does not show that the model fails the check.
    """
    if isinstance(error, ProviderModelVerificationInconclusiveError):
        # create_chat_completion() already found the check inconclusive, e.g. a streaming check through another api.
        raise error
    if isinstance(error, APIConnectionError):
        raise ProviderModelVerificationInconclusiveError(describe_provider_error(error)) from error
    status_code: Optional[int] = None
    if isinstance(error, APIStatusError):
        status_code = error.status_code
    if isinstance(error, ProviderCheckRejectedError):
        # another api's connection error or timeout is a 502 or a 504, which the rule below finds inconclusive.
        status_code = error.rejection.status_code
    if status_code is None:
        return
    message = str(error).lower()
    if (
        status_code in INCONCLUSIVE_STATUS_CODES
        or status_code >= 500
        or any(marker in message for marker in BILLING_ERROR_MARKERS)
        or any(marker in message for marker in ACCOUNT_POLICY_ERROR_MARKERS)
    ):
        raise ProviderModelVerificationInconclusiveError(describe_provider_error(error)) from error


def log_check_failure(check: Callable, provider_model: ProviderModel, error: Exception) -> None:
    """
    Log that one of a provider model's checks failed.

    A provider's http error (an :class:`~openai.APIStatusError`, such as a 404 for a retired model, or a 400 for a
    listed image or video model that can't chat) is the provider's expected answer about the model, which verification
    deactivates, so it is a WARNING without a traceback, described by :func:`describe_provider_error`, never with the
    provider's own text (#1299). An error about the account or the provider never gets here: see
    :func:`raise_if_inconclusive`. Any other exception is an ERROR with its traceback, since it may be a bug in the
    check itself.

    :param check: The check that failed, e.g. :func:`verify_model_text_input`.
    :param provider_model: The model that failed the check.
    :param error: The exception that the check's call to the provider raised.
    """
    check_name = check.__name__ + "()"
    if isinstance(error, (APIStatusError, ProviderCheckRejectedError)):
        description = describe_provider_error(error)
        logger.warning(
            "provider model %s failed %s. The provider answered %s.", provider_model.name, check_name, description
        )
        return
    logger.error("error during %s for provider model %s", check_name, provider_model.name, exc_info=True)


def provider_api_key(provider_model: ProviderModel) -> Optional[str]:
    """
    Return the api key of a model's Provider, for a check's call to the provider.

    :param provider_model: The model that is checked.
    :returns: The decrypted api key, or None if its Secret has no value.
    :raises SmarterValueError: if the Provider has no api key Secret, which the check's
        ``except`` handles as a failed check.
    """
    api_key = provider_model.provider.api_key
    if api_key is None:
        raise SmarterValueError(f"Provider {provider_model.provider.name} has no api key.")
    return api_key.get_secret(update_last_accessed=False)


def content_part_text(part) -> str:
    """
    Return the text of one part of a message's content, or an empty string if it is not a text part.

    Some providers, e.g. Mistral, return a message's content as a list of typed parts, such as
    ``{"type": "thinking", ...}`` and ``{"type": "text", "text": "..."}``. The openai client
    passes them on as dicts, or as objects with attributes.

    :param part: One part of the content, a dict or an object.
    :returns: The part's text, if its type is ``text``, and otherwise an empty string.
    """
    if isinstance(part, dict):
        part_type = part.get("type")
        text = part.get("text")
    else:
        part_type = getattr(part, "type", None)
        text = getattr(part, "text", None)
    if part_type != "text":
        return ""
    if not isinstance(text, str):
        return ""
    return text


def charge_verification(provider_model: ProviderModel, response) -> None:
    """
    Charge the tokens of a check's chat completion to the model's Provider.

    A check calls the provider with the Provider's own api key, so its tokens are billed like any prompt's. They are
    charged to the Provider alone: no user, account or LLMClient made the call. A response without integer token
    counts, e.g. a stream's, is not charged.

    :param provider_model: The model that was checked.
    :param response: The provider's chat completion.
    """
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    prompt_tokens = getattr(usage, "prompt_tokens", None)
    completion_tokens = getattr(usage, "completion_tokens", None)
    total_tokens = getattr(usage, "total_tokens", None)
    for count in (prompt_tokens, completion_tokens, total_tokens):
        if not isinstance(count, int):
            return
    provider = provider_model.provider
    queue_create_charge(
        provider.record_locator,
        ChargeTypes.PROMPT_COMPLETION.value,
        prompt_tokens,  # type: ignore[arg-type]
        completion_tokens,  # type: ignore[arg-type]
        total_tokens,  # type: ignore[arg-type]
        provider=provider.name,
        model=provider_model.name,
        priced_as=priced_provider_name(provider),
    )


def create_chat_completion(provider_model: ProviderModel, **kwargs):
    """
    Send a check's request to the model's Provider, in the api that it speaks, and charge its tokens to the Provider.

    A Provider that speaks OpenAI's Chat Completions api, as most do, is called with the ``openai`` package, which
    the check pointed at it. A Provider that speaks another api, e.g. Anthropic's Messages, is called through its
    :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi`, which
    translates the request and the answer (ADR-045). Its errors are raised as :class:`ProviderCheckRejectedError`.

    The api of another kind takes whole requests only, so the streaming check can't be run through it: that check
    is inconclusive, and leaves the model's verification as it was.

    :param provider_model: The model that is checked, whose name is the request's model.
    :param kwargs: The request's other parameters, e.g. ``messages``.
    :returns: The chat completion, or for OpenAI's api and ``stream=True``, its stream.
    :raises ProviderCheckRejectedError: If another api rejects or fails the request.
    :raises ProviderModelVerificationInconclusiveError: For a streaming check through another api.
    """
    provider = provider_model.provider
    if provider.api == OPENAI_CHAT_COMPLETIONS:
        response = openai.chat.completions.create(model=provider_model.name, **kwargs)
        charge_verification(provider_model, response)
        return response
    if kwargs.get("stream"):
        raise ProviderModelVerificationInconclusiveError(
            f"the streaming check needs the {OPENAI_CHAT_COMPLETIONS} api, and {provider.name} speaks {provider.api}"
        )
    request: SmarterDictType = dict(kwargs)
    request["model"] = provider_model.name
    provider_api = build_provider_api(provider.api, provider.base_url, provider_api_key(provider_model))
    try:
        response = provider_api.complete(request)
    except Exception as e:
        rejection = provider_api.rejection_of(e)
        if rejection is None:
            raise
        raise ProviderCheckRejectedError(rejection) from e
    charge_verification(provider_model, response)
    return response


def completion_text(response) -> str:
    """
    Return the stripped text of a chat completion's first choice.

    The content is usually a string. Some providers return a list of typed parts instead, whose
    text parts are joined (see :func:`content_part_text`).

    :param response: A chat completion.
    :returns: The text, or an empty string when the message has none, as when a reasoning model runs out of tokens.
    """
    content = response.choices[0].message.content
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    texts = []
    for part in content:
        texts.append(content_part_text(part))
    text = "".join(texts)
    return text.strip()


def verify_model_streaming(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model streams its answer: a streamed request returns at least one chunk.

    A Provider that speaks an api other than OpenAI's can't be checked, so its check is inconclusive: see
    :func:`create_chat_completion`.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.STREAMING
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))
        response = create_chat_completion(
            provider_model,
            messages=[user_message("Hello")],
            stream=True,
            max_completion_tokens=10,
        )
        # Try to get the first chunk from the stream
        first_chunk = next(iter(response), None)
        success = first_chunk is not None
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_streaming, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_tools(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model accepts a request that offers it a tool, ``get_weather``.

    The check passes if the request succeeds, whether or not the model calls the tool.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.TOOLS
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))
        create_chat_completion(
            provider_model,
            messages=[user_message("What is the weather in Boston?")],
            tools=[
                ChatCompletionFunctionToolParam(
                    type="function",
                    function=FunctionDefinition(
                        name="get_weather",
                        description="Get the weather in a given city",
                        # a JSON Schema: its keys are JSON Schema's, not the OpenAI protocol's.
                        parameters={
                            "type": "object",
                            "properties": {"city": {"type": "string"}},
                            "required": ["city"],
                        },
                    ),
                )
            ],
            max_completion_tokens=10,
        )
        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_tools, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_text_input(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model accepts a text prompt, "Hello".

    The check passes if the request succeeds. The answer is not read.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.TEXT_INPUT
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))
        create_chat_completion(
            provider_model,
            messages=[user_message("Hello")],
            max_completion_tokens=5,
        )
        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_text_input, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_image_input(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model accepts a prompt that contains an image, a PNG of one pixel.

    The check passes if the request succeeds. The answer is not read.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.IMAGE_INPUT
    )
    if provider_model_verification.is_valid:
        return True

    try:
        # Example: using a small PNG image as base64 (replace with a real image in production)
        dummy_image_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAoMBgQnQn1wAAAAASUVORK5CYII="
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))
        create_chat_completion(
            provider_model,
            messages=[
                user_message(
                    [
                        text_part("What is in this image?"),
                        ChatCompletionContentPartImageParam(
                            type="image_url",
                            image_url=ImageURL(url=f"data:image/png;base64,{dummy_image_b64}"),
                        ),
                    ],
                )
            ],
            max_completion_tokens=5,
        )
        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_image_input, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_audio_input(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model's Provider transcribes an audio file: one second of silence.

    The request names the transcription model ``gpt-4o-transcribe``, not the model that is verified, so the check proves
    only that the Provider's api transcribes audio. It is sent with the ``openai`` package.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.AUDIO_INPUT
    )
    if provider_model_verification.is_valid:
        return True

    try:
        # Generate a 1-second silent WAV file in memory
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 16000)
        buffer.seek(0)

        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))

        # Try transcription (you can also try translation if needed)
        openai.audio.transcriptions.create(model="gpt-4o-transcribe", file=buffer)

        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_audio_input, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_fine_tuning(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the Provider accepts a fine-tuning job of the model.

    The job names a training file that doesn't exist, so a Provider that validates the file rejects the job, and the
    check fails, even for a model that can be fine-tuned.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.FINE_TUNING
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))

        # Attempt to create a fine-tuning job with minimal dummy data
        # This will likely fail due to missing training file, but if the model is unsupported,
        # OpenAI will return a specific error about model support.
        openai.fine_tuning.jobs.create(
            model=provider_model.name, training_file="file-xxxxxxxxxxxxxxxxxxxxxxx"  # Dummy file ID
        )
        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_fine_tuning, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_search(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Fail the search check, always, because OpenAI has withdrawn its search endpoint.

    A model whose ``supports_search`` field is on can therefore never pass its verification.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: False.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.SEARCH
    )

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_code_interpreter(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model is one of those known to have a code interpreter.

    No request is sent: the model's name is looked up in a list, of ``gpt-4o`` and ``gpt-4-turbo``.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.CODE_INTERPRETER
    )
    if provider_model_verification.is_valid:
        return True

    # List of known models that support code interpreter as of June-2025
    code_interpreter_models = [
        "gpt-4o",
        "gpt-4-turbo",
    ]

    success = provider_model.name in code_interpreter_models

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    if not success:
        logger.error(
            "Provider model %s does not support code interpreter. Known supported models: %s",
            provider_model.name,
            code_interpreter_models,
        )
    return success


def verify_model_text_to_image(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model generates an image from a text prompt.

    The request is sent with the ``openai`` package. The image is not read.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.TEXT_TO_IMAGE
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))

        # Attempt to generate an image with a simple prompt
        openai.images.generate(model=provider_model.name, prompt="A red apple on a table", n=1, size="256x256")
        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_text_to_image, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_text_to_audio(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model generates speech from a sentence.

    The request is sent with the ``openai`` package. The audio is not read.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.TEXT_TO_AUDIO
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))

        # Attempt to generate audio from text
        openai.audio.speech.create(
            model=provider_model.name, input="Hello, this is a test.", voice="alloy"  # Use a default voice
        )
        success = True
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_text_to_audio, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_text_to_text(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model answers a text prompt with text.

    It is the same check as :func:`verify_model_text_input`, recorded as a verification of its own.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.TEXT_TO_TEXT
    )
    if provider_model_verification.is_valid:
        return True

    success = verify_model_text_input(provider_model=provider_model)

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    if not success:
        logger.error(
            "Provider model %s does not support text to text. Ensure it supports text input.",
            provider_model.name,
        )
    return success


def verify_model_translation(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model translates "Hello" into Spanish: its answer must contain "hola".

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.TRANSLATION
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))

        response = create_chat_completion(
            provider_model,
            messages=[user_message("Translate this to Spanish: Hello")],
            max_completion_tokens=VERIFICATION_MAX_COMPLETION_TOKENS,
        )
        content = completion_text(response).lower()
        success = "hola" in content
        if not success:
            logger.error(
                "provider model %s did not translate 'Hello' to Spanish. finish_reason: %s, response: %s",
                provider_model.name,
                response.choices[0].finish_reason,
                content[:200],
            )
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_translation, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


def verify_model_summarization(provider_model: ProviderModel, **kwargs) -> bool:
    """
    Check that the model summarizes a paragraph in ten words or fewer, as the prompt asks.

    An empty answer fails the check.

    :param provider_model: The model.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises ProviderModelVerificationInconclusiveError: If the error is about the account or the provider, not the
        model.
    """
    success = False
    logger.debug("for provider model: %s", provider_model)

    provider_model_verification = get_model_verification_for_type(
        provider_model=provider_model, verification_type=ProviderModelVerificationTypes.SUMMARIZATION
    )
    if provider_model_verification.is_valid:
        return True

    try:
        configure_openai_module(provider_model.provider.base_url, provider_api_key(provider_model))

        long_text = (
            "OpenAI is an AI research and deployment company. "
            "Our mission is to ensure that artificial general intelligence benefits all of humanity. "
            "We are committed to ensuring that artificial general intelligence—AI systems that are generally smarter than humans—"
            "benefits all of humanity. We will build safe and beneficial AGI, or help others achieve this goal."
        )
        response = create_chat_completion(
            provider_model,
            messages=[user_message(f"Summarize this into 10 words or less: {long_text}")],
            max_completion_tokens=VERIFICATION_MAX_COMPLETION_TOKENS,
        )
        summary = completion_text(response)
        success = 0 < len(summary.split()) <= 10
        if not success:
            logger.error(
                "provider model %s did not summarize the text in 10 words or less. finish_reason: %s, response: %s",
                provider_model.name,
                response.choices[0].finish_reason,
                summary[:200],
            )
    except Exception as e:
        raise_if_inconclusive(e)
        log_check_failure(verify_model_summarization, provider_model, e)
        success = False

    set_model_verification(provider_model_verification=provider_model_verification, is_successful=success)
    return success


_MODEL_CHECKS: tuple[tuple[str, Callable[..., bool]], ...] = (
    ("supports_streaming", verify_model_streaming),
    ("supports_tools", verify_model_tools),
    ("supports_text_input", verify_model_text_input),
    ("supports_image_input", verify_model_image_input),
    ("supports_audio_input", verify_model_audio_input),
    ("supports_fine_tuning", verify_model_fine_tuning),
    ("supports_search", verify_model_search),
    ("supports_code_interpreter", verify_model_code_interpreter),
    ("supports_image_generation", verify_model_text_to_image),
    ("supports_audio_generation", verify_model_text_to_audio),
    ("supports_text_generation", verify_model_text_to_text),
    ("supports_translation", verify_model_translation),
    ("supports_summarization", verify_model_summarization),
)
"""Each ``supports_*`` field of a provider model, and the check that it calls for, in the order they run."""


def _run_model_checks(provider_model: ProviderModel) -> bool:
    """
    Run the check of each ``supports_*`` field that is set, until one fails.

    The checks use the blackball method: one failed check fails the model, and the checks after it are not run.

    :param provider_model: The provider model.
    :returns: True if every check that ran passed.
    :raises ProviderModelVerificationInconclusiveError: If a check's provider error is about the account or the
        provider rather than the model.
    """
    success = True
    for field_name, check in _MODEL_CHECKS:
        # getattr(provider_model, "supports_streaming") reads provider_model.supports_streaming.
        is_supported = getattr(provider_model, field_name)
        if is_supported:
            # "and" calls the check only while success is still True.
            success = success and check(provider_model=provider_model)
    return success


def _record_model_verification(provider_model: ProviderModel, success: bool) -> None:
    """
    Activate a provider model that passed its checks, or deactivate one that failed, and send the signal that says so.

    :param provider_model: The provider model.
    :param success: True if the model passed every check.
    """
    if success:
        provider_model.is_active = True
        provider_model.save(update_fields=["is_active"])
        model_verification_success.send(sender=ProviderModel, provider_model=provider_model)
    else:
        provider_model.is_active = False
        provider_model.save(update_fields=["is_active"])
        model_verification_failure.send(sender=ProviderModel, provider_model=provider_model)


def verify_provider_model(provider_model_id, **kwargs):
    """
    Run every check that the provider model's ``supports_*`` fields call for, then activate or deactivate it.

    A model that passes every check is activated, and one that fails any is deactivated. When a check's provider error
    is about the account or the provider rather than the model (see :func:`raise_if_inconclusive`), the run stops and
    the model is left as it was. A model whose Provider has no API key is skipped, and an id without a model is logged
    as an error.

    :param provider_model_id: The id of the :class:`~smarter.apps.backoffice.provider.models.ProviderModel` to verify.
    :param kwargs: Unused.
    """

    try:
        provider_model = ProviderModel.objects.get(id=provider_model_id)
    except ProviderModel.DoesNotExist:
        logger.error(
            "Provider model with id %s does not exist",
            provider_model_id,
        )
        return

    if provider_model.provider.api_key is None:
        # a built-in Provider is created without a key when its environment variable is not set. Its
        # models cannot be verified, and must not be deactivated, until it has one: see initialize_providers.
        logger.warning(
            "skipped provider model %s: its provider %s has no API key.",
            provider_model.name,
            provider_model.provider.name,
        )
        return

    try:
        success = _run_model_checks(provider_model)
    except ProviderModelVerificationInconclusiveError as e:
        logger.warning(
            "verification of provider model %s is inconclusive, so it remains %s. The provider answered %s.",
            provider_model.name,
            "active" if provider_model.is_active else "inactive",
            e,
        )
        return

    _record_model_verification(provider_model, success)
