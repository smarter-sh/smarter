"""
Docs: the platform's public reference pages, for people who write manifests or call the Smarter API.

Somebody who writes their first manifest needs an example that works, and the exact list of fields. A developer who
writes a client needs a description of every API route. A website that documents one version of Smarter can't be right
for every installation, so each platform serves these pages itself. They are generated from its own code, and always
describe the version that is running. Anyone may read them, without signing in.

**What it provides**

- **The pages of the manifests**: :mod:`~smarter.apps.core.docs.views.views` has the example manifests and the JSON
  Schemas, for every kind of Smarter Application Manifest (SAM).
- **The page of the API**: :mod:`~smarter.apps.core.docs.views.openapi` has the page that displays the API's OpenAPI
  document.
- **What every website needs**: :mod:`~smarter.apps.core.docs.views.webserver` answers ``/robots.txt``,
  ``/sitemap.xml`` and ``/favicon.png``, and the health checks of Kubernetes.
- **The examples as files**: ``manage.py generate_example_manifests`` writes all of them to a folder. See
  :mod:`~smarter.apps.core.docs.management.commands.generate_example_manifests`.

:mod:`~smarter.apps.core.docs.urls` lists the pages, which are mounted at ``/docs/``.

**How it works**

For example, a user wants to create their first LLMClient:

1. They open ``/docs/manifest/llmclient/``. Django checks that ``llmclient`` is a kind, and returns the web console, a
   single-page application (ADR-035).
2. The console requests the example from the public CLI API, at ``/api/v1/cli/example-manifest/llmclient/``. The broker
   of the kind generates it.
3. The user copies the example into a file and changes it. To learn which values a field accepts, they open
   ``/docs/json-schema/llmclient/``, whose content comes from the Pydantic models that will validate their manifest.
4. They run ``smarter apply`` with the file.

**What it doesn't do**

- It contains no example or schema. The broker and the models of each kind define them, in the kind's own app, so
  a new kind has its pages without a change here.
- It doesn't serve the OpenAPI document itself. :mod:`smarter.apps.backoffice.api.v1.contract` generates it, and serves
  it at ``/api/v1/openapi.json``.
- Guides, tutorials and the reference of the Python code are at https://docs.smarter.sh, which Sphinx builds from
  ``docs/source/`` in the repository.

The app has no Django models and no kind of manifest of its own.
"""
