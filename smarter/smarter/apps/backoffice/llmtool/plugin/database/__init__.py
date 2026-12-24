"""
A PLugin that uses a remote SQL database server to retrieve its return data.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The authentication credential for the remote SQL database connection.
    2. Smarter SQL Connection: The complete connection configuration to the remote SQL database server (host, port, secret, ssh key, username, etc.).
    3. Smarter SQL Plugin: The plugin that defines the SQL query and it's parameters to run against the remote SQL database server.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the SQL Plugin.

The Stackademy example project's SQL Plugin is built from these four resources. Their manifests are in
the `smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__ repository:

- `data/manifests/website/secrets/stackademy-catalog-db-password.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/secrets/stackademy-catalog-db-password.yaml>`__
- `data/manifests/website/connections/sql/stackademy-catalog-db.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/connections/sql/stackademy-catalog-db.yaml>`__
- `data/manifests/website/plugins/sql/stackademy-sql.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/plugins/sql/stackademy-sql.yaml>`__
- `data/manifests/website/llm-clients/stackademy-sql.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/llm-clients/stackademy-sql.yaml>`__

:class:`SqlPlugin` combines the classes of this package, each of which holds one part of the plugin:

    - ``records``: its manifest and database rows.
    - ``example``: its example manifest.
    - ``tool_calls``: its query, run with the LLM's arguments, and the query's results.
    - ``interpolation``: the LLM's arguments, written into the query as escaped SQL literals.
    - ``common``: the logging switch, limit and error class that these modules share.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.const import (
    MANIFEST_KIND,
)

from .example import SqlPluginExample
from .tool_calls import SqlPluginToolCalls


class SqlPlugin(SqlPluginToolCalls, SqlPluginExample):
    """
    Implements a plugin that executes SQL queries on a remote SQL database server to retrieve data.

    This class provides the logic for integrating SQL-based plugins into the Smarter platform. It supports
    manifest-driven configuration, parameter validation, and secure query execution. The plugin can be
    instantiated from either a manifest (Pydantic model) or an existing Django ORM instance.

    Key Features:

        - Accepts plugin configuration via manifest or ORM model.
        - Validates and recasts parameter definitions to conform to OpenAI function calling schema.
        - Interpolates user-provided arguments into SQL queries, with basic escaping for safety.
        - Executes queries using a remote SQL connection and returns results in JSON format.
        - Handles errors related to configuration, connection, and query execution.
        - Provides example manifest generation for testing and documentation.

    Usage:

        - Instantiate with a manifest or ORM model.
        - Use `tool_call_fetch_plugin_response()` to execute SQL queries with arguments from OpenAI tool calls.
        - Use `plugin_data_django_model` to convert manifest data to a Django ORM-compatible dictionary.
        - Use `example_manifest()` to generate a sample manifest for this plugin type.

    .. note::

        - SQL queries are interpolated using simple string replacement; ensure queries are safe and parameterized.
        - The maximum query length is limited to prevent excessive database load.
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
        is invoked for SQL-based plugins.

        :returns: The string identifier representing the plugin kind.
        :rtype: str

        :example:

            >>> plugin = SqlPlugin()
            >>> plugin.kind
            'sql'
        """
        return MANIFEST_KIND
