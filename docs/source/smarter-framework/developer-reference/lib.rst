Smarter Framework Library
==============================

``smarter.lib`` is the library that every Smarter app builds on. It extends Django and other third-party packages where the
platform needs more than they offer, and it keeps those extensions thin. It sits below the apps and imports nothing from
them, so any app may use any part of it.

- **Web framework**: :doc:`Django <lib/django>` base models, base views, middleware, validators and feature switches, and
  :doc:`social-core <lib/social-core>` for signing in with LinkedIn.
- **Background work and caching**: the :doc:`Celery configuration <lib/celery-config>`, and
  :doc:`caching <lib/caching>` in Redis.
- **Data and types**: :doc:`JSON <lib/json>` encoding, :doc:`type aliases <lib/typing>`, and the message and tool types of
  the :doc:`OpenAI library <lib/openai>`.
- **Reports**: the :doc:`building blocks <lib/reports>` of the usage reports, and the
  :doc:`significance tests <lib/significance>` of A/B test reports.
- **Diagnosis and testing**: :doc:`logging <lib/logging>` that can be switched on per component and streamed to the
  web console, and the :doc:`base classes <lib/unittest>` of the unit tests.

.. toctree::
   :maxdepth: 1
   :caption: Technical Reference

   lib/django
   lib/caching
   lib/json
   lib/celery-config
   lib/logging
   lib/openai
   lib/reports
   lib/significance
   lib/social-core
   lib/typing
   lib/unittest
