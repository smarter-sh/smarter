"""
A Plugin that gives the LLM access to the open web: searching it, and reading web pages.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The api key of a web search API, such as Brave Search or Tavily.
    2. Smarter Websearch Plugin: The plugin that configures web search, web page reading, and the domains that may be
       accessed.
    3. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the Websearch
       Plugin.

.. note::

    The WebsearchPlugin is modeled on the web search and web fetch tools of Claude itself. Its single tool performs one
    of two operations per call:

    - **search**: given a ``query``, search the web via a web search API, and return ranked results, each with a
      ``title``, ``url``, ``snippet`` and, if known, ``published`` date.
    - **fetch**: given a ``url``, read the web page, and return its main content as Markdown, with its ``title`` and
      ``final_url``.

    The LLM can narrow each call, e.g. with ``allowed_domains`` to search one website, or ``freshness`` to find recent
    news, but can never widen the plugin's own policy.

    **Security:**

    - Requests are restricted to public https hosts, redirects are validated, and response sizes and timeouts are
      bounded, to prevent server-side request forgery. See :py:mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`.
    - The manifest's allowed and blocked domains are enforced on search results, on fetched URLs, and on every redirect.
    - Websites' robots.txt files are obeyed, unless the manifest disables it.
    - The web search API key is stored in a Smarter Secret. It is never included in manifests, tool responses, or error
      messages.
    - Web content is returned as data, with a note that it is untrusted and must not be followed as instructions, to
      mitigate prompt injection.
    - Web failures, e.g. a page that does not exist, are returned to the LLM as an ``error``, so that it can recover,
      rather than raised.

.. sphinx note: /_example-manifests/ is the clone of smarter-sh/example-manifests that docs/source/conf.py makes.

.. literalinclude:: /_example-manifests/smarter/plugins/websearch/websearch-research-assistant.yaml
    :language: yaml
    :caption: 1.) Example Websearch Plugin Manifest

From `plugins/websearch/websearch-research-assistant.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/websearch/websearch-research-assistant.yaml>`__
in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. literalinclude:: /_example-manifests/smarter/llm-clients/llmclient-example.yaml
    :language: yaml
    :caption: 2.) Example LLMClient Manifest

From `llm-clients/llmclient-example.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/llm-clients/llmclient-example.yaml>`__ in the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with
    Lawrence McDaniel as co-author. It is experimental, and will be documented.

:class:`WebsearchPlugin` combines the classes of this package, each of which holds one part of the plugin:

    - ``records``: its manifest and database rows.
    - ``example``: its example manifest.
    - ``tool``: its tool definition.
    - ``operations``: searching the web, and fetching a page.
    - ``tool_calls``: the LLM's arguments, checked against the manifest, and the operation they ask for.
    - ``common``: the logging switch, notes to the LLM and error class that these modules share.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.const import (
    MANIFEST_KIND,
)

from .example import WebsearchPluginExample
from .tool import WebsearchPluginTool
from .tool_calls import WebsearchPluginToolCalls


class WebsearchPlugin(WebsearchPluginToolCalls, WebsearchPluginTool, WebsearchPluginExample):
    """
    A plugin whose tools search the web, and read web pages.

    The manifest chooses the search api, Brave Search or Tavily, and the country, language, safe search and freshness of
    its results. A page is read by its url, if the website's robots.txt permits it, and converted to Markdown.

    The manifest's lists of allowed and blocked domains apply to both. The LLM can narrow them in a call, but never
    widen them. Results and pages are cached, and every search, page and failure sends a signal.

    Either tool works without the other: a documentation assistant searches one website, and a reader summarizes the
    pages that people link to.

    See :class:`~smarter.apps.backoffice.llmtool.models.PluginDataWebsearch`,
    :mod:`smarter.apps.backoffice.llmtool.plugin.web.providers` and
    :mod:`smarter.apps.backoffice.llmtool.plugin.web.fetch`.
    """

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        """
        Initialize the plugin, from its manifest or from its database rows.

        :param args: The positional arguments of :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`.
        :param manifest: The plugin's manifest, or None to load the plugin from its database rows.
        :param kwargs: The other keyword arguments of :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`,
            e.g. ``plugin_id``.
        """
        super().__init__(*args, manifest=manifest, **kwargs)

    @property
    def kind(self) -> str:
        """
        Return the kind of the plugin's manifest.

        :returns: ``WebsearchPlugin``.
        """
        return MANIFEST_KIND
