"""
A Plugin that uses a remote REST API server to retrieve its return data.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The authentication credential for the remote API connection.
    2. Smarter API Connection: The complete connection configuration to the remote REST API server (base url,
       authentication method, api key, timeout, proxy, etc.).
    3. Smarter API Plugin: The plugin that defines the API endpoint, HTTP method, headers, body and parameters to send
       to the remote REST API server. It declares at least one parameter, a value that the LLM passes to the API.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the API
       Plugin.

The Stackademy example project's API Plugin is built from these four resources. Their manifests are in the
`smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__ repository:

- `src/frontoffice/secrets/stackademy-catalog-api-key.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/secrets/stackademy-catalog-api-key.yaml>`__
- `src/frontoffice/connections/api/stackademy-catalog-api.yaml.tpl
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/connections/api/stackademy-catalog-api.yaml.tpl>`__
- `src/frontoffice/plugins/api/stackademy-api.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/plugins/api/stackademy-api.yaml>`__
- `src/frontoffice/llm-clients/stackademy-api.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/llm-clients/stackademy-api.yaml>`__

:class:`ApiPlugin` combines the classes of this package, each of which holds one part of the plugin:

    - ``records``: its manifest and database rows.
    - ``example``: its example manifest.
    - ``resolution``: the HTTP request that the LLM's arguments resolve to.
    - ``tool_calls``: the request to the remote API, and its response.
    - ``request``: the request itself, :class:`ApiPluginRequest`.
    - ``common``: the logging switch, limit and error class that these modules share.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .example import ApiPluginExample
from .tool_calls import ApiPluginToolCalls


class ApiPlugin(ApiPluginToolCalls, ApiPluginExample):
    """
    A plugin whose tool sends an HTTP request to a REST api, and returns the response to the LLM.

    The manifest names an ApiConnection, which has the api's base url, credentials and timeout, and describes the
    request: the endpoint, the method, the static ``urlParams``, ``headers`` and ``body``, and the ``parameters`` that
    the LLM supplies.

    The LLM's arguments become part of the request:

    - an argument that the endpoint names, e.g. ``{location}``, is put in the path, url encoded;
    - any other is a url parameter of a ``GET`` or ``DELETE``, or a field of the JSON body of a ``POST``, ``PUT`` or
      ``PATCH``, and replaces a static value of the same name.

    Only the responses to a ``GET`` are cached, and a failed request never is. A response of many rows is cut to the
    plugin's ``limit``, and to :data:`~smarter.apps.backoffice.llmtool.plugin.api.common.MAX_API_RESULTS`.

    .. code-block:: python

        plugin = ApiPlugin(user_profile=user_profile, name="stackademy_api")
        plugin.tool_call_fetch_plugin_response({"description": "Python", "max_cost": 500})

    :param args: Passed on to :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`.
    :param manifest: The manifest to create or update the plugin from, if any.
    :param kwargs: Passed on to :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`, e.g. ``user_profile``
        and ``name``.
    """

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        super().__init__(*args, manifest=manifest, **kwargs)

    @property
    def kind(self) -> str:
        """
        Return the kind of the plugin's manifest.

        :returns: ``ApiPlugin``.
        """
        return MANIFEST_KIND
