SQL LLMTool Plugin
==================

The SqlPlugin lets an assistant answer from a database. A manifest declares a parameterized SQL
query and describes its parameters in plain words. The model never sees the query: it chooses
the parameter values, and Smarter runs the query with them over a Connection whose credentials
are kept as a Secret. This 60-second video shows it at work.

.. raw:: html

   <iframe width="560" height="315" src="https://www.youtube.com/embed/CmIQVkFM7OI" title="The SqlPlugin in 60 seconds" frameborder="0" allowfullscreen></iframe>

For a full example, see the ``stackademy_sql`` plugin in :doc:`the Stackademy manifests
</smarter-framework/smarter-manifests/stackademy>`.

Changing data
-------------

A plugin reads unless its manifest says otherwise. With ``access: write``, its query is one ``INSERT``, ``UPDATE``,
``DELETE`` or ``REPLACE`` statement:

.. code-block:: yaml

   sqlData:
     access: write
     sqlQuery: INSERT INTO visits (patient, starts_at) VALUES ({patient}, {starts_at})

The model still sees only the parameters, and each value reaches the database as an escaped literal. It is told how many rows
changed, e.g. ``{"rowsChanged": 1}``, or why the statement failed, so that it can tell the person truthfully whether
their visit was booked. Smarter runs the statement once.

- **Reads stay current.** Smarter caches query results for an hour. It stops doing so for every plugin on a
  Connection that a plugin writes to, and on the Connection of a Database, so a visit shows as soon as it is booked.
- **Someone can approve each change.** Name the plugin's tool in the LLMClient's approval settings, and the statement
  waits for a person's decision. See :doc:`ADR-046 </adr/046-tool-call-approvals>`.
- **The login sets the outer limit.** Give the Connection a login that may change only the tables the app needs.

Technical References
--------------------

- Class Reference: :py:class:`smarter.apps.backoffice.llmtool.plugin.database.SqlPlugin`
- Django ORM Model: :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataSql`
- :doc:`SAM Broker <../sam/brokers/sql-plugin>`
- :doc:`SAM Pydantic Class Reference <../sam/models/sql-plugin>`


.. automodule:: smarter.apps.backoffice.llmtool.plugin.database
   :members:
   :undoc-members:
   :inherited-members:
   :show-inheritance:
