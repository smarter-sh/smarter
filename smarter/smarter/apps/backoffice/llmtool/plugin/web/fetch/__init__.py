"""
Reading web pages for the WebsearchPlugin.

:py:func:`fetch_page` downloads a web page by URL, and returns its main content as Markdown,
which is compact, and preserves the structure and links that an LLM needs to understand
and cite a page.

**Behavior:**

- ``http`` URLs are upgraded to ``https``. Other schemes are rejected.
- The plugin's domain policy is enforced on the URL, and on every redirect.
- ``robots.txt`` is obeyed, per RFC 9309, unless the plugin disables it: if robots.txt is
  missing (4xx) the page may be read, and if it is unreachable (5xx, or a network error)
  the page may not.
- Only text formats are read: HTML, XHTML, plain text, Markdown, JSON, XML, RSS, Atom and
  CSV. Binary formats, e.g. PDF and images, are rejected.
- HTML is converted to Markdown. Scripts, styles, forms and embedded media are removed. If
  the page has a ``<main>`` or ``<article>`` element, only it is read. Otherwise page
  navigation, headers, footers and sidebars are removed. Links are made absolute, so that
  the LLM can cite, and read, them.
- Content longer than the plugin's limit is truncated, at a word boundary.

All requests are made with :py:mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`.

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.

The package's modules:

    - ``fetcher``: :func:`~.fetcher.fetch_page`, which fetches a page.
    - ``tool_call``: a page fetch as a tool call, which the tool runner executes.
    - ``markdown``: an HTML page, rendered as Markdown.
    - ``robots``: a site's robots.txt rules.
    - ``page``: the fetched page, its error, and the helpers for its url and text.
    - ``const``: the limits, headers and content types of a fetch.
"""
