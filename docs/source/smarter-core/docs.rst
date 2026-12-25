Docs
====

The Django app :mod:`smarter.apps.core.docs` serves the reference pages of your own platform at ``/docs/``: an example
manifest and the JSON Schema of each kind of resource, and the OpenAPI document of the
:doc:`Smarter API </smarter-framework/smarter-api>`. Each page describes the release that your platform runs, and anyone may
read it without signing in.

The web console shows the pages. The app checks the address, for example that ``/docs/manifest/llmclient/`` names a real
kind, and answers with the console, which reads the rest from the public api.

.. automodule:: smarter.apps.core.docs.views.views
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.docs.views.openapi
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.docs.management.commands.generate_example_manifests
    :members:
    :undoc-members:
    :show-inheritance:
