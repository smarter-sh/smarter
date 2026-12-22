Record Locators and Dependency Trees
====================================

Every Smarter resource has a record locator, which a manifest returns as ``status.recordLocator``: the
lower-cased name of the resource's Django model, a hyphen, and the row's hashed id, e.g.
``llmclient-rMTAwMDAxMwx`` or ``pluginmeta-rMTAwMDAyMwx``. The web console addresses a resource's manifest
page, where its manifest can be edited, by the same hashed id, so a record locator is enough to build the url
of that page, without a database query.

The dependency tree, :func:`~smarter.apps.backoffice.dashboard.dependency_tree.dependency_tree`, uses this to describe a resource and, recursively, every resource that it
uses, each by its record locator, with its owner and the path of its manifest page, so that a console page
can draw the tree with a link on each resource. The Architecture tab of the Prompt Engineer's Workbench draws
an LLMClient's tree this way. Each kind of resource says what it uses in its broker's
``references()``, the opposite of ``dependents()``, which says what depends on it and keeps a resource that
is still in use from being deleted.

.. code-block:: python

    from smarter.apps.backoffice.dashboard.dependency_tree import dependency_tree
    from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import SAMLLMClientBroker

    broker = SAMLLMClientBroker(None, name="stackademy_sql", kind="LLMClient", user_profile=user_profile)
    print(dependency_tree(broker).model_dump_json(indent=2))

.. code-block:: text

    LLMClient stackademy_sql            /workbench/llm-clients/rMTAwMDAyMgx/manifest/
    ├── Provider openai                 /provider/providers/rMTAwMDAwNwx/
    │   └── Secret openai_api_key       /secret/secrets/rMTAwMDAxMQx/
    └── SqlPlugin stackademy_sql        /llm-tools/plugins/rMTAwMDAyMwx/
        ├── Provider openai             /provider/providers/rMTAwMDAwNwx/
        │   └── Secret openai_api_key   /secret/secrets/rMTAwMDAxMQx/
        └── SqlConnection stackademy_catalog_db           /connection/connections/sql-connection/rMTAwMDAwMQx/
            └── Secret stackademy_catalog_db_password /secret/secrets/rMTAwMDAxNQx/

A resource that two others use appears under each of them. A resource that the user may not read keeps its
kind and record locator, but not its name, its owner, its url, or what it uses in turn.

The web console's page of each kind of resource is built from its record locator by
:mod:`smarter.apps.backoffice.dashboard.console_pages`.

.. automodule:: smarter.lib.manifest.record_locator
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.dependency_tree
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.console_pages
   :members:
   :undoc-members:
   :show-inheritance:
