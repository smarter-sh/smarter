Websearch LLMTool Plugin
========================

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.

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
