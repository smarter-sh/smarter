"""
A Plugin that uses a remote REST API server to retrieve its return data.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The authentication credential for the remote API connection.
    2. Smarter API Connection: The complete connection configuration to the remote REST API server (base url, authentication method, api key, timeout, proxy, etc.).
    3. Smarter API Plugin: The plugin that defines the API endpoint, HTTP method, headers, body and parameters to send to the remote REST API server. It declares at least one parameter, a value that the LLM passes to the API.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the API Plugin.

The Stackademy example project's API Plugin is built from these four resources. Their manifests are in
the `smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__ repository:

- `data/manifests/website/secrets/stackademy-catalog-api-key.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/secrets/stackademy-catalog-api-key.yaml>`__
- `data/manifests/website/connections/api/stackademy-catalog-api.yaml.tpl <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/connections/api/stackademy-catalog-api.yaml.tpl>`__
- `data/manifests/website/plugins/api/stackademy-api.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/plugins/api/stackademy-api.yaml>`__
- `data/manifests/website/llm-clients/stackademy-api.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/llm-clients/stackademy-api.yaml>`__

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
    Implements a plugin that sends HTTP requests to a remote REST API server to retrieve data.

    This class provides the logic for integrating REST API-based plugins into the Smarter platform. It supports
    manifest-driven configuration, parameter validation, and authenticated request execution. The plugin can be
    instantiated from either a manifest (Pydantic model) or an existing Django ORM instance.

    Key Features:

        - Accepts plugin configuration via manifest or ORM model.
        - Validates and recasts parameter definitions to conform to OpenAI function calling schema.
        - Interpolates user-provided arguments into ``{placeholder}`` path segments of the endpoint, with URL encoding.
        - Sends remaining arguments as URL query string parameters (``GET``, ``DELETE``) or as JSON body fields (``POST``, ``PUT``, ``PATCH``).
        - Executes requests using a remote API connection, which supplies the base url, authentication and timeout.
        - Handles errors related to configuration, connection, and request execution.
        - Provides example manifest generation for testing and documentation.

    Usage:

        - Instantiate with a manifest or ORM model.
        - Use `tool_call_fetch_plugin_response()` to execute API requests with arguments from OpenAI tool calls.
        - Use `plugin_data_django_model` to convert manifest data to a Django ORM-compatible dictionary.
        - Use `example_manifest()` to generate a sample manifest for this plugin type.

    .. note::

        - Static ``urlParams``, ``headers`` and ``body`` from the manifest are sent with every request. Arguments
          from the LLM tool call take precedence over static values of the same name.
        - The maximum number of returned rows is limited to prevent excessive load on the remote API.
        - Only ``GET`` responses are cached. Failed requests are never cached.
        - Logging is controlled via feature switches and log level settings.

    .. seealso::

        - OpenAI Function Calling: https://platform.openai.com/docs/guides/function-calling?api-mode=prompt
        - Smarter Plugin Manifest Documentation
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
        Returns the kind identifier for this plugin.

        This property provides the canonical string used to distinguish the plugin type within the Smarter platform.
        The value is derived from the plugin manifest constant and is used for registration, serialization, and
        manifest validation.

        The kind is typically referenced in plugin manifests and API payloads to ensure the correct plugin logic
        is invoked for API-based plugins.

        :returns: The string identifier representing the plugin kind.
        :rtype: str

        :example:

            >>> plugin = ApiPlugin()
            >>> plugin.kind
            'api'
        """
        return MANIFEST_KIND
