"""
A Plugin that searches for images with the Brave Image Search API, and returns a JSON list of image urls.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: a Brave Search API key.
    2. Smarter ImageSearch Plugin: The plugin that configures the image search parameters and filters.
    3. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the
       ImageSearch Plugin.

.. note::

    The ImageSearchPlugin is powered by the `Brave Image Search API
    <https://api-dashboard.search.brave.com/app/documentation/image-search/get-started>`__. Its manifest's
    ``spec.imageSearchData.searchParams`` map 1:1 to the API's query parameters, and its
    ``spec.imageSearchData.filters`` are applied by Smarter to the API's results. The LLM supplies the query, and
    optionally a smaller number of images. The tool returns a JSON list of strings, e.g.
    ``["https://example.com/cat.png"]``:

    - Only the https urls of the original images are returned, never Brave's thumbnails.
    - Images are filtered by file type, minimum size, and the domain of the web page that they come from.
    - The images that pass the filters are shuffled, so that each search, including one answered from the cache, returns
      a random selection of them, in random order.
    - Unless ``validateUrls`` is false, only urls that respond to a HEAD request with HTTP 200, and not with a web page,
      are returned. Requests are made with :py:func:`smarter.apps.backoffice.llmtool.plugin.safe_http.fetch`, so only
      public hosts are contacted.
    - If the Brave Search API key is unavailable, or the search fails, the tool returns an empty list, and logs a
      warning. When the api key is missing, the warning explains how to create it.

.. sphinx note: /_example-manifests/ is the clone of smarter-sh/example-manifests that docs/source/conf.py makes.

.. literalinclude:: /_example-manifests/smarter/plugins/image-search/image-search-safe.yaml
    :language: yaml
    :caption: Example ImageSearch Plugin Manifest

From `plugins/image-search/image-search-safe.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/image-search/image-search-safe.yaml>`__ in
the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. note::

    **Experimental.** The ImageSearchPlugin was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with
    Lawrence McDaniel as co-author. It is experimental.

:class:`ImageSearchPlugin` combines the classes of this package, each of which holds one part of the plugin:

    - ``records``: its manifest and database rows.
    - ``example``: its example manifest.
    - ``tool``: its tool definition.
    - ``search``: the Brave request, and the images that pass its filters.
    - ``tool_calls``: the LLM's arguments, and the images that the search returns.
    - ``brave``: the Brave Image Search API's limits, response and errors.
    - ``results``: filtering image results by url and file type, and their order.
    - ``validation``: checking that an image url still serves an image.
    - ``common``: the logging switch, limits and error classes that these modules share.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.const import (
    MANIFEST_KIND,
)

from .example import ImageSearchPluginExample
from .tool import ImageSearchPluginTool
from .tool_calls import ImageSearchPluginToolCalls


class ImageSearchPlugin(ImageSearchPluginToolCalls, ImageSearchPluginTool, ImageSearchPluginExample):
    """
    A plugin whose tool searches for images with the Brave Image Search API, and returns their urls.

    The manifest sets the search's parameters (count, country, language, safe search and spellcheck), and filters the
    images by file type, minimum size and website. Only https urls are returned, and, by default, only those that
    respond with HTTP 200.

    The search's results are cached, and each call returns a random selection of them. Without its api key, the plugin
    returns an empty list, and logs how to create the key.

    It suits a kid-friendly image search of Wikimedia Commons, for example, or diagrams that illustrate documentation.

    See :class:`~smarter.apps.backoffice.llmtool.models.PluginDataImageSearch`.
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

        :returns: ``ImageSearchPlugin``.
        """
        return MANIFEST_KIND
