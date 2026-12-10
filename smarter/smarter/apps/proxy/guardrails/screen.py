"""
Screen the requests that a Proxy relays, and the provider's answers, with the Proxy's guardrails.

:class:`ProxyGuardrailScreen` runs the :class:`~smarter.apps.guardrail.services.GuardrailPipeline` of a Proxy's
``spec.guardrails``, the same pipeline that screens an LLMClient's prompts, on the text that
:mod:`smarter.apps.proxy.guardrails.formats` finds in the provider's own JSON:

- :meth:`~ProxyGuardrailScreen.screen_request` runs the input guardrails on the caller's latest user message, before
  the request is sent. A block raises :class:`~smarter.apps.proxy.exceptions.ProxyGuardrailBlockedError`, so the
  provider is never called, and the request costs nothing. A redaction is written into the request that is sent.
- :meth:`~ProxyGuardrailScreen.screen_response` runs the output guardrails on the answer, before it is returned. A
  block replaces the answer with the error; a redaction is written into the answer. A streamed answer is screened
  whole: the forwarder reads the provider's stream to its end before it returns any of it, because a guardrail can
  only judge, and redact, text that it has seen. See :ref:`the Proxy's documentation <smarter-proxy-guardrails>`
  for the latency that this costs.

The pipeline only understands an OpenAI chat completion's request and response, so the screen hands it one, with
each piece of the provider's text as a content part, and writes what the pipeline changed back to where each piece
came from.

The tokens of the guardrails' own LLM calls, e.g. an LLM judge's, are collected in :attr:`ProxyGuardrailScreen.usage`,
so that the forwarder charges them like the relayed request.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from smarter.apps.guardrail.services import GuardrailPipeline, GuardrailStage
from smarter.apps.guardrail.services.strategies.clients import (
    GuardrailUsage,
    metered_usage,
)
from smarter.apps.guardrail.services.text_extraction import (
    read_segment,
    write_segment,
)
from smarter.apps.provider.services.text_completion.contracts import (
    PipelineResult,
    TextSegment,
)
from smarter.apps.proxy.exceptions import ProxyGuardrailBlockedError
from smarter.apps.proxy.guardrails.formats import (
    ApiFamily,
    SSEEvent,
    StreamSlot,
    api_family,
    compact_json,
    parse_json,
    parse_sse,
    request_segments,
    response_segments,
    serialize_sse,
    stream_slots,
    vendor_error,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.account.models import UserProfile
    from smarter.apps.proxy.models import Proxy
    from smarter.lib.drf.models import SmarterAuthToken

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING, SmarterWaffleSwitches.GUARDRAIL_LOGGING]
)

DEFAULT_BLOCKED_MESSAGE = "A guardrail blocked this content."
"""The error's message, for a guardrail that has none."""


def canonical_request(texts: list[str]) -> SmarterDictType:
    """
    A chat completion request, for the guardrail pipeline, whose latest user message has one text part per text.

    :param texts: The texts.
    :returns: The request.
    """
    parts = [{"type": "text", "text": text} for text in texts]
    request = {"messages": [{"role": "user", "content": parts}]}
    return request


def canonical_request_path(index: int) -> str:
    """The path of a text in :func:`canonical_request`'s request."""
    return f"messages[0].content[{index}].text"


def canonical_response(texts: list[str]) -> SmarterDictType:
    """
    A chat completion response, for the guardrail pipeline, whose one choice has one text part per text.

    :param texts: The texts.
    :returns: The response.
    """
    parts = [{"type": "text", "text": text} for text in texts]
    message = {"role": "assistant", "content": parts}
    response = {"choices": [{"index": 0, "message": message}]}
    return response


def canonical_response_path(index: int) -> str:
    """The path of a text in :func:`canonical_response`'s response."""
    return f"choices[0].message.content[{index}].text"


def screened_texts(result: PipelineResult, texts: list[str], stage: GuardrailStage) -> list[str]:
    """
    The texts, as the pipeline left them, e.g. redacted.

    :param result: The pipeline's result.
    :param texts: The texts, as they were.
    :param stage: The pipeline's stage, whose canonical paths the texts are at.
    :returns: Each text, as the pipeline left it.
    """
    retval = []
    for i, text in enumerate(texts):
        if stage == GuardrailStage.PRE:
            path = canonical_request_path(i)
        else:
            path = canonical_response_path(i)
        screened = read_segment(result.payload, path)
        if screened is None:
            screened = text
        retval.append(screened)
    return retval


@dataclass
class ScreenedResponse:
    """
    An answer, as the output guardrails left it.

    :ivar content: The answer's body, redacted if a guardrail redacted it.
    :ivar blocked: The error to return instead, if a guardrail blocked it.
    """

    content: bytes
    blocked: Optional[ProxyGuardrailBlockedError] = None


class ProxyGuardrailScreen:
    """
    The guardrails of one request that a Proxy relays.

    :param proxy: The Proxy, whose ``spec.guardrails`` screen the request.
    :param user_profile: The caller, whose account the guardrails' events name.
    :param smarter_api_key: The Smarter API key that sent the request, whose key_id the events name, or None.
    :param path: The request's path, which says the provider API's family. A path of no family, e.g.
        ``embeddings``, is not screened.
    """

    def __init__(
        self,
        proxy: "Proxy",
        user_profile: "UserProfile",
        smarter_api_key: Optional["SmarterAuthToken"] = None,
        path: str = "",
    ):
        self.proxy = proxy
        self.family: Optional[ApiFamily] = api_family(path)
        self.usage: list[GuardrailUsage] = []
        if self.family is None:
            self.pipeline = GuardrailPipeline([])
            return
        key_id = smarter_api_key.key_id if smarter_api_key is not None else None
        self.pipeline = GuardrailPipeline.for_proxy(proxy, account=user_profile.account, key_id=key_id)

    def __repr__(self) -> str:
        family = self.family.value if self.family else None
        return f"<{self.__class__.__name__} proxy={self.proxy.name} family={family}>"

    @property
    def screens_requests(self) -> bool:
        """Whether the Proxy has input guardrails for the request's API family."""
        guardrails = self.pipeline.guardrails_for(GuardrailStage.PRE)
        return bool(guardrails)

    def screens_response(self, status: int) -> bool:
        """
        Whether the Proxy has output guardrails that screen an answer of this status.

        Only successful answers are screened: a provider's error carries no answer.

        :param status: The provider's HTTP status.
        :returns: True if the answer must be screened.
        """
        if status < 200 or status >= 300:
            return False
        guardrails = self.pipeline.guardrails_for(GuardrailStage.POST)
        return bool(guardrails)

    def take_usage(self) -> list[GuardrailUsage]:
        """
        The tokens of the guardrails' LLM calls since the last call, which the caller charges.

        :returns: The usage of each call.
        """
        usage = self.usage
        self.usage = []
        return usage

    def blocked_error(self, result: PipelineResult, guardrail_stage: str) -> ProxyGuardrailBlockedError:
        """
        The error to return for a block, in the provider API's own format.

        :param result: The pipeline's result.
        :param guardrail_stage: ``input`` or ``output``.
        :returns: The error.
        """
        message = result.fallback_message or DEFAULT_BLOCKED_MESSAGE
        body = vendor_error(self.family, message)
        error = ProxyGuardrailBlockedError(message, body, guardrail_stage)
        return error

    def run(self, texts: list[str], stage: GuardrailStage) -> PipelineResult:
        """
        Run the pipeline of a stage on texts, and keep the tokens of its LLM calls.

        :param texts: The texts.
        :param stage: The stage.
        :returns: The pipeline's result.
        """
        with metered_usage() as meter:
            if stage == GuardrailStage.PRE:
                result = self.pipeline.run_pre(canonical_request(texts))
            else:
                result = self.pipeline.run_post(canonical_response(texts))
        self.usage.extend(meter)
        return result

    def screen_request(self, body: bytes) -> bytes:
        """
        Run the input guardrails on the caller's latest user message.

        :param body: The request's body.
        :returns: The body to send: as it was, or with the guardrails' redactions.
        :raises ProxyGuardrailBlockedError: if a guardrail blocked it.
        """
        if not self.screens_requests:
            return body
        data = parse_json(body)
        if not isinstance(data, dict):
            return body
        segments = request_segments(self.family, data)  # type: ignore[arg-type]
        if not segments:
            return body
        texts = [segment.text for segment in segments]
        result = self.run(texts, GuardrailStage.PRE)
        if result.blocked:
            logger.info("Proxy %s: a guardrail blocked a request.", self.proxy.name)
            raise self.blocked_error(result, "input")
        screened = screened_texts(result, texts, GuardrailStage.PRE)
        changed = write_texts(data, segments, screened)
        if changed is None:
            return body
        logger.info("Proxy %s: the guardrails changed a request.", self.proxy.name)
        retval = compact_json(changed).encode()
        return retval

    def screen_response(self, content: bytes, content_type: str) -> ScreenedResponse:
        """
        Run the output guardrails on the provider's answer: a whole response, or a whole server-sent event stream.

        :param content: The answer's body.
        :param content_type: Its content type.
        :returns: The answer, as the guardrails left it.
        """
        if content_type.startswith("text/event-stream"):
            return self.screen_stream(content)
        data = parse_json(content)
        if isinstance(data, list):
            document: SmarterDictType = {"chunks": data}
        elif isinstance(data, dict):
            document = data
        else:
            return ScreenedResponse(content)
        segments = response_segments(self.family, document)  # type: ignore[arg-type]
        texts = [segment.text for segment in segments]
        screened = self.screen_answer(texts)
        if isinstance(screened, ProxyGuardrailBlockedError):
            return ScreenedResponse(content, screened)
        changed = write_texts(document, segments, screened)
        if changed is None:
            return ScreenedResponse(content)
        if isinstance(data, list):
            changed = changed["chunks"]
        logger.info("Proxy %s: the guardrails changed an answer.", self.proxy.name)
        return ScreenedResponse(compact_json(changed).encode())

    def screen_stream(self, content: bytes) -> ScreenedResponse:
        """
        Run the output guardrails on a whole server-sent event stream.

        A redacted slot's text is written in its first piece, and its other pieces are emptied, so that the caller's
        SDK, which adds the pieces up, gets the redacted text. The events that repeat a slot's whole text get it too.

        :param content: The stream.
        :returns: The stream, as the guardrails left it.
        """
        events = parse_sse(content)
        slots = stream_slots(self.family, events)  # type: ignore[arg-type]
        names = list(slots)
        texts = [slots[name].text for name in names]
        screened = self.screen_answer(texts)
        if isinstance(screened, ProxyGuardrailBlockedError):
            return ScreenedResponse(content, screened)
        changed = False
        for name, text in zip(names, screened):
            slot = slots[name]
            if text == slot.text:
                continue
            rewrite_slot(events, slot, text)
            changed = True
        if not changed:
            return ScreenedResponse(content)
        logger.info("Proxy %s: the guardrails changed a streamed answer.", self.proxy.name)
        return ScreenedResponse(serialize_sse(events))

    def screen_answer(self, texts: list[str]) -> list[str] | ProxyGuardrailBlockedError:
        """
        Run the output guardrails on the texts of an answer.

        :param texts: The texts.
        :returns: The texts as the guardrails left them, or the error, if a guardrail blocked them.
        """
        if not texts:
            return texts
        result = self.run(texts, GuardrailStage.POST)
        if result.blocked:
            logger.info("Proxy %s: a guardrail blocked an answer.", self.proxy.name)
            return self.blocked_error(result, "output")
        screened = screened_texts(result, texts, GuardrailStage.POST)
        return screened


def write_texts(data: SmarterDictType, segments: list[TextSegment], texts: list[str]) -> Optional[SmarterDictType]:
    """
    Write the guardrails' texts where their segments came from.

    :param data: The provider's JSON.
    :param segments: The segments, with their paths in ``data``.
    :param texts: The new text of each segment.
    :returns: A copy of ``data`` with the texts that changed, or None if none did.
    """
    changed = None
    for segment, text in zip(segments, texts):
        if text == segment.text:
            continue
        source = changed if changed is not None else data
        changed = write_segment(source, segment.path or "", text)
    return changed


def rewrite_slot(events: list[SSEEvent], slot: StreamSlot, text: str) -> None:
    """
    Write a slot's new text into a stream's events: whole into its first piece, and in each copy, and empty the rest.

    :param events: The stream's events, which are changed.
    :param slot: The slot.
    :param text: Its new text.
    """
    for i, delta in enumerate(slot.deltas):
        new_text = text if i == 0 else ""
        event = events[delta.event]
        event.data = write_segment(event.data, delta.path, new_text)
        event.changed = True
    for copy in slot.copies:
        event = events[copy.event]
        event.data = write_segment(event.data, copy.path, text)
        event.changed = True


__all__ = [
    "ProxyGuardrailScreen",
    "ScreenedResponse",
    "canonical_request",
    "canonical_response",
    "rewrite_slot",
    "write_texts",
]
