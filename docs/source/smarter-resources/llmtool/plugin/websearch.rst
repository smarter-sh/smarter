Websearch LLMTool Plugin
========================

A WebsearchPlugin lets an LLMClient look things up on the web. An LLM's own knowledge ends on the day that its training did,
so it can't know this week's news, a price that changed yesterday or a page that somebody just linked to. With this plugin
it searches, reads the pages that look useful, and cites them, so that a person can check the answer.

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental.

How It Works
------------

The plugin is one tool with two operations, and the manifest turns on either or both:

- **Search** takes a query, and returns a title, a url and a snippet for each result. It calls a search api, Brave's or
  Tavily's, and needs an api key.
- **Fetch** takes a url, and returns the page's text as Markdown. Smarter reads the page itself, so it needs no key.

With both, the LLM works as a person does: it searches, chooses a result, and reads that page in full before it answers.
Fetch alone makes a plugin that reads the links that people paste. Search alone answers from snippets, which is quicker and
less thorough.

When an operation fails, e.g. because a page is missing, the LLM is told why, so that it can try another page or say what
it couldn't find.

The Manifest
------------

.. literalinclude:: /_example-manifests/smarter/plugins/websearch/websearch-research-assistant.yaml
   :language: yaml
   :caption: websearch-research-assistant.yaml

From `plugins/websearch/websearch-research-assistant.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/websearch/websearch-research-assistant.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

``spec.websearchData`` has ``search``, ``fetch`` or both, and the settings that they share:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Field
     - Meaning
   * - ``search.provider``
     - ``brave`` or ``tavily``.
   * - ``search.apiKey``
     - The name of the Secret that holds the search api's key. The key itself never goes in a manifest.
   * - ``search.maxResults``
     - The most results of one search, 1 to 20. The default is 5, and the LLM may ask for fewer.
   * - ``search.safeSearch``
     - Filters adult content: ``off``, ``moderate`` (the default) or ``strict``.
   * - ``search.country``, ``search.language``
     - Two-letter codes, e.g. ``us`` and ``en``, for local results. Tavily ignores the country.
   * - ``search.freshness``
     - Only what was published in the last ``day``, ``week``, ``month`` or ``year``. The LLM may choose another for one search.
   * - ``fetch.maxCharacters``
     - How much of a page the LLM receives, 1,000 to 100,000 characters. The default is 20,000, and the rest of a longer page is
       cut off.
   * - ``fetch.respectRobotsTxt``
     - Whether to obey a website's ``robots.txt``, true by default.
   * - ``allowedDomains``, ``blockedDomains``
     - Where the plugin may look. See the next section.
   * - ``timeout``
     - Seconds to wait for each request, 1 to 60. The default is 15.
   * - ``cacheTtl``
     - Seconds to keep results and pages, up to a day. The default is an hour, and ``0`` keeps nothing.

``spec.selector`` and ``spec.prompt`` are the same for every kind of plugin: see :ref:`llmtool-plugin-selector`.

Limiting It to Sources That You Trust
-------------------------------------

An assistant that may read anything will sometimes quote a bad source. ``allowedDomains`` confines it to the websites that you
choose, for both searching and reading, and ``blockedDomains`` excludes some. Each domain includes its subdomains, so
``python.org`` covers ``docs.python.org``. The LLM can narrow the lists for one call, and can never widen them. This turns the
plugin into something more specific, such as an assistant that answers from one product's documentation.

What a page says is somebody else's writing, and it may hold instructions that are meant for your LLM. Smarter labels every result as
untrusted data, and tells the LLM to follow no instructions in it. Fetch reads https pages at public addresses only. For an
LLMClient that also holds private data or can take actions, add a :doc:`Guardrail <../../smarter-guardrail>` with ``stage: tool``,
which screens each result before the LLM reads it.

The Search Api's Key
--------------------

1. Get a key from the `Brave Search API <https://brave.com/search/api/>`__, or from Tavily, as
   :doc:`Tavily web search <../../../smarter-framework/technologies/tavily>` describes.
2. Store it in a :doc:`Secret <../../smarter-secret>`, e.g. ``brave_search_api_key``.
3. Name the Secret in ``search.apiKey``, and apply the plugin.

The `other examples <https://github.com/smarter-sh/example-manifests/tree/main/smarter/plugins/websearch>`__ include a news monitor,
a documentation assistant and a reader of links that needs no key.

Choosing Another Kind
---------------------

For pictures, use an :doc:`ImageSearchPlugin <image-search>`. For your own documents, use a
:doc:`Vectorsearch <../../smarter-vectorsearch>`. A website that offers an api answers more reliably through an
:doc:`ApiPlugin <api>` than through its pages.

Technical References
--------------------

- Class Reference: :py:class:`smarter.apps.backoffice.llmtool.plugin.web.websearch.WebsearchPlugin`
- Django ORM Model: :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataWebsearch`
- Web search APIs: :py:mod:`smarter.apps.backoffice.llmtool.plugin.web.providers`
- Reading web pages: :py:mod:`smarter.apps.backoffice.llmtool.plugin.web.fetch`
- Safe HTTP requests: :py:mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`
- :doc:`Tavily web search <../../../smarter-framework/technologies/tavily>`: what Tavily is, and how to set up its API key
- :doc:`SAM Broker <../sam/brokers/websearch-plugin>`
- :doc:`SAM Pydantic Class Reference <../sam/models/websearch-plugin>`

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.websearch
    :members:
    :undoc-members:
    :inherited-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.providers
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.providers.base
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.providers.brave
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.providers.tavily
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.providers.search
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.fetch.fetcher
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.fetch.tool_call
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.fetch.markdown
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.fetch.robots
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.fetch.page
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.web.fetch.const
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.safe_http
    :members:
    :undoc-members:
    :show-inheritance:
