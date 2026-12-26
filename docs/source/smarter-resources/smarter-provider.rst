Smarter Provider
=====================

.. warning::

   **The Smarter Provider app contains edge features that are under active development. Some
   features may be incomplete, untested, or subject to change. Use at your own risk.**

   Legacy LLM providers (OpenAI, Anthropic, MetaAI, GoogleAI and DeepSeek) are stable and will work as expected.

Overview
--------

The Smarter Provider app connects third-party LLM providers to the Smarter Platform.

.. image:: /_static/resources/provider.svg
   :alt: On the left: OpenAI, GPT models; Anthropic, Claude models; Google, Gemini models; Any other, a company, or
         your own. In the middle, Provider: Does it answer?; Does it stream?; Can it call tools?; Can it read
         images?. On the right: Every account, may use its models; Every LLMClient, names the one it wants; Every
         call, counted, with its cost. Smarter repeats the tests, so a model that stops working is noticed.
   :width: 100%
   :class: img-bottom-margin

Rather than wiring each provider in through manual, one-off configuration, it
exposes a structured onboarding process that validates a provider's models before
they become available to Smarter Resources. As part of that process, the app runs
a battery of verification checks confirming that a provider's models are compatible
with the Smarter Resource feature set, and it re-runs those checks periodically
so compatibility doesn't silently drift over time.

A Provider belongs to the platform as a whole, so onboarding one is a platform
administrator's job: only a superuser may apply or delete a Provider. Every
account may use the Providers that the platform offers.

Smarter calls the built-in Providers' APIs from its own pods. A Provider at any
other ``base_url`` is called through the tool worker, which holds no credential
of the platform's and reaches only public addresses, so its host never needs to
be on the platform's egress allowlist (:doc:`ADR-038 <../adr/038-tool-isolation-and-egress>`).
Such a Provider's responses arrive whole: a streamed response through a Proxy
arrives as one chunk. A Provider whose ``base_url`` is an LLMHost's endpoint, in
the cluster, is called from Smarter's pods.


Usage Reports
-------------

A Provider's usage reports count every call that Smarter made to it: an LLMClient's model calls, a
:doc:`Proxy <smarter-proxy>`'s requests, and the :doc:`Guardrails <smarter-guardrail>`' own LLM
calls, with their tokens and cost, per day, week, month or year, by user, account, Smarter API key,
model and source. A superuser also sees what the provider itself billed over the same range, read
from the provider's own cost and usage api with an admin key that a Secret named
``<provider name>_admin_api_key`` holds, and how much of it Smarter didn't record. See
:doc:`provider/reports`.

.. note::

  The Smarter Provider app is included in v0.11.0 and later. It moves the management of LLM provider
  API credentials from configuration files and deployment scripts into Provider manifests.


.. seealso::

    - :doc:`Smarter Installation Guide <../smarter-platform/installation>`
    - :doc:`OpenAI Getting Started Guide <../smarter-framework/guides/openai-api-getting-started-guide>`
    - :doc:`Adding an LLM Provider <../smarter-platform/system-administration/llm-providers-and-extensions/adding-an-llm-provider>`

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   provider/api
   provider/const
   provider/egress
   provider/management
   provider/manifest
   provider/models
   provider/reports
   provider/serializers
   provider/services
   provider/signals
   provider/tasks
   provider/utils
   provider/verification
   provider/views
