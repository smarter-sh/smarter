# pylint: disable=W0613,C0115
"""
The Provider app's Django signals: a Provider's and a model's verification, a Provider's changes of state, and embeddings.

- ``provider_verification_requested`` and ``model_verification_requested`` ask for a verification. The app's
  receivers (:mod:`smarter.apps.backoffice.provider.receivers`) queue its Celery task. The ``_success`` and
  ``_failure`` signals report its result;
- ``provider_activated`` and the others of each pair, e.g. ``provider_suspended`` and ``provider_unsuspended``, are
  sent by the ``Provider`` model when its state changes, and logged by the receivers;
- ``embed_started``, ``embed_success`` and ``embed_failed`` describe an embedding of a vectorstore's texts by a
  Provider. Their receivers log them;
- ``llm_request_retried`` reports a request that a Provider's model rejected, which the harness changed and sent
  again, having learned what the model accepts;
- ``llm_context_compacted`` and ``llm_context_compaction_failed`` report a long conversation that the harness
  compacted, or failed to, before a request;
- ``provider_billing_read`` and ``provider_billing_failed`` report a read of what a Provider's vendor billed, from its
  usage and cost api.
"""

from django.dispatch import Signal

model_verification_requested = Signal()
model_verification_success = Signal()
model_verification_failure = Signal()

provider_verification_requested = Signal()
provider_verification_success = Signal()
provider_verification_failure = Signal()

provider_suspended = Signal()
provider_unsuspended = Signal()

provider_deprecated = Signal()
provider_undeprecated = Signal()

provider_activated = Signal()
provider_deactivated = Signal()

provider_flagged = Signal()
provider_unflagged = Signal()

embed_started = Signal()
"""
Signal sent when embedding starts.

Arguments:
    sender (type): The sender of the signal, typically the class initiating the embedding.
    backend (SmarterVectorstoreBackend): The backend being used for embedding.
    provider (Provider): The provider associated with the vectorstore.
    user_profile (UserProfile): The profile of the user associated with the embedding.

Example::

    embed_started.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

embed_success = Signal()
"""
Signal sent when embedding completes successfully.

Arguments:
    sender (type): The sender of the signal, typically the class initiating the embedding.
    backend (SmarterVectorstoreBackend): The backend being used for embedding.
    provider (Provider): The provider associated with the vectorstore.
    user_profile (UserProfile): The profile of the user associated with the embedding.

Example::

    embed_success.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

embed_failed = Signal()
"""
Signal sent when embedding fails.

Arguments:
    sender (type): The sender of the signal, typically the class initiating the embedding.
    backend (SmarterVectorstoreBackend): The backend being used for embedding.
    provider (Provider): The provider associated with the vectorstore.
    user_profile (UserProfile): The profile of the user associated with the embedding.

Example::

    embed_failed.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

llm_request_retried = Signal()
"""
Signal sent when a Provider's model rejects a prompt's request, and the harness sends it again, changed to what the.

rejection taught it. See :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.completions`.

Arguments:
    provider_name (Optional[str]): The Provider's name.
    model (str): The model that rejected the request.
    parameter (str): What it rejected: ``temperature``, ``reasoning_effort`` or ``tools``.
    retry (str): How the request is sent again: :data:`RETRY_DEFAULT_TEMPERATURE`, :data:`RETRY_SUPPORTED_EFFORT`,
        :data:`RETRY_NO_REASONING`, :data:`RETRY_WITHOUT_TOOLS`, :data:`RETRY_WITHOUT_QUESTIONS` or
        :data:`RETRY_WITHOUT_IMAGES`.

Example::

    llm_request_retried.send(
        sender=self.learn_from_rejection, provider_name="openai", model="gpt-6-luna", parameter="temperature",
        retry="default_temperature",
    )
"""

RETRY_DEFAULT_TEMPERATURE = "default_temperature"
"""The ``retry`` of :data:`llm_request_retried`: sent again without its temperature, at the model's default."""

RETRY_SUPPORTED_EFFORT = "supported_reasoning_effort"
"""The ``retry`` of :data:`llm_request_retried`: sent again, once the model's supported reasoning efforts are known."""

RETRY_NO_REASONING = "no_reasoning"
"""The ``retry`` of :data:`llm_request_retried`: sent again with reasoning effort ``none``, so that the model uses tools."""

RETRY_WITHOUT_TOOLS = "without_tools"
"""The ``retry`` of :data:`llm_request_retried`: sent again without its tools, which the model can't use."""

RETRY_WITHOUT_QUESTIONS = "without_questions"
"""The ``retry`` of :data:`llm_request_retried`: sent again without the tools with which the LLM asks questions."""

RETRY_WITHOUT_IMAGES = "without_images"
"""The ``retry`` of :data:`llm_request_retried`: sent again without its images, which the model can't read."""

llm_context_compacted = Signal()
"""
Signal sent when the harness compacts a long conversation before a request: it cleared old tool results, or had the.

LLM summarize the older turns, or both. See
:mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`. Its arguments are
counts and names, never the conversation's text, nor the summary.

Arguments:
    provider_name (Optional[str]): The Provider's name.
    model (str): The model of the request that was compacted.
    prompt_id (Optional[int]): The chat session's Prompt id.
    trigger (str): Why: ``threshold``, before the request passed its share of the limit, or ``overflow``, after the
        model rejected it as too long.
    tokens_before (int): The request's estimated tokens before the compaction.
    tokens_after (int): Its estimated tokens after.
    summarized_messages (int): How many messages the summary covers in all, or 0.
    cleared_results (int): How many tool results the requests send cleared.

Example::

    llm_context_compacted.send(
        sender=self.compact_context, provider_name="openai", model="gpt-6-luna", prompt_id=42, trigger="threshold",
        tokens_before=27410, tokens_after=9120, summarized_messages=38, cleared_results=4,
    )
"""

llm_context_compaction_failed = Signal()
"""
Signal sent when the harness fails to summarize a long conversation, e.g. the provider rejected the summary's request.

The request is sent anyway: its oldest turns are cut, as they were before compaction existed.

Arguments:
    provider_name (Optional[str]): The Provider's name.
    model (str): The model that was to write the summary.
    prompt_id (Optional[int]): The chat session's Prompt id.
    error (str): Why it failed: the exception's class and the provider's message.
"""

provider_billing_read = Signal()
"""
Signal sent when Smarter reads what a Provider's vendor billed over a range of days, from the vendor's usage and cost.

api, with the Provider's admin key. A cached read sends nothing.

Arguments:
    provider (Provider): The Provider.
    vendor (str): The vendor whose api was read, e.g. ``openai`` or ``anthropic``.
    start (date): The range's first day.
    end (date): The range's last day.

Example::

    provider_billing_read.send(sender=cached_billed_usage, provider=provider, vendor="openai", start=start, end=end)
"""

provider_billing_failed = Signal()
"""
Signal sent when what a Provider's vendor billed can't be read: the Provider has no admin key or vendor that Smarter.

can read, or the vendor refused or failed.

Arguments:
    provider (Provider): The Provider.
    vendor (str): The vendor, or an empty string when Smarter can't read the Provider's billing.
    error (str): The error's message.

Example::

    provider_billing_failed.send(sender=read_billing, provider=provider, vendor="openai", error=str(e))
"""
