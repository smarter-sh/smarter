Django Rest Framework
========================

The ``drf`` app, :mod:`smarter.apps.core.drf`, holds Smarter's API keys and its additions to the
`Django REST framework <https://www.django-rest-framework.org/>`_ (DRF), on which the platform's REST api is built.

- **API keys**: the ``SmarterAuthToken`` resource, its manifest, the pages and the api that manage it, and the
  authentication of a request by its key. Smarter stores only a key's digest, so the key itself is shown once, when it
  is created. See :doc:`smarter-drf/token-authentication` and :doc:`smarter-drf/api-key-manager`.
- **Request handling**: middleware, parsers, serializers, throttling and base classes for views.
- **Usage reports** of the API keys: see :doc:`smarter-drf/reports`.

These are additions alone: DRF itself is used unmodified, so its own documentation applies to Smarter's views.

.. toctree::
    :maxdepth: 2
    :caption: Smarter Django REST Framework Extensions

    smarter-drf/api-key-manager
    smarter-drf/caching
    smarter-drf/manifest
    smarter-drf/middleware
    smarter-drf/models
    smarter-drf/parsers
    smarter-drf/reports
    smarter-drf/serializers
    smarter-drf/signals
    smarter-drf/student-keys
    smarter-drf/tasks
    smarter-drf/templatetags
    smarter-drf/throttling
    smarter-drf/token-authentication
    smarter-drf/urls
    smarter-drf/view-helpers
    smarter-drf/views
