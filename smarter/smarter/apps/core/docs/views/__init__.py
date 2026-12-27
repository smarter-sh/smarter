"""
The views of the Docs app: the public reference pages, and the few files that every website serves.

- :mod:`~smarter.apps.core.docs.views.views`: the example manifests and the JSON Schemas of the SAM kinds.
- :mod:`~smarter.apps.core.docs.views.openapi`: the page of the API's OpenAPI document.
- :mod:`~smarter.apps.core.docs.views.webserver`: ``robots.txt``, ``sitemap.xml``, the site's icon and the health
  checks.

:mod:`smarter.apps.core.docs.urls` mounts the first two under ``/docs/``, and :mod:`smarter.urls.console` the third at
the root of the platform's host. None of them requires a login.
"""
