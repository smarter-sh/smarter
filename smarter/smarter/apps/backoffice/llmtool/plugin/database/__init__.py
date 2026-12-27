"""
A PLugin that uses a remote SQL database server to retrieve its return data.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The authentication credential for the remote SQL database connection.
    2. Smarter SQL Connection: The complete connection configuration to the remote SQL database server (host, port,
       secret, ssh key, username, etc.).
    3. Smarter SQL Plugin: The plugin that defines the SQL query and it's parameters to run against the remote SQL
       database server.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the SQL
       Plugin.

The Stackademy example project's SQL Plugin is built from these four resources. Their manifests are in the
`smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__ repository:

- `src/frontoffice/secrets/stackademy-catalog-db-password.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/secrets/stackademy-catalog-db-password.yaml>`__
- `src/frontoffice/connections/sql/stackademy-catalog-db.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/connections/sql/stackademy-catalog-db.yaml>`__
- `src/frontoffice/plugins/sql/stackademy-sql.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/plugins/sql/stackademy-sql.yaml>`__
- `src/frontoffice/llm-clients/stackademy-sql.yaml
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/llm-clients/stackademy-sql.yaml>`__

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
    A plugin whose tool runs a SQL statement, and returns its result to the LLM.

    The manifest names a SqlConnection, which has the database's address and credentials, and gives the statement, with
    a placeholder, e.g. ``{username}``, for each of the ``parameters`` that the LLM supplies.

    Each argument is written into the statement as an escaped SQL literal
    (:mod:`~smarter.apps.backoffice.llmtool.plugin.database.interpolation`), so it can't add SQL of its own. ``access``
    says whether the statement only reads, which lets its result be cached, or changes rows. A query's rows are cut to
    the plugin's ``limit``, and to :data:`~smarter.apps.backoffice.llmtool.plugin.database.common.MAX_SQL_QUERY_LENGTH`.

    .. code-block:: python

        plugin = SqlPlugin(user_profile=user_profile, name="stackademy_sql")
        plugin.tool_call_fetch_plugin_response({"description": "AI"})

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

        :returns: ``SqlPlugin``.
        """
        return MANIFEST_KIND
