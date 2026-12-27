"""
What every Smarter API endpoint shares: who may call it, and how it reads a request.

A developer calls Smarter from a script, a CI pipeline or a mobile app, and identifies themselves with an API key. The
key must work in the same way for every endpoint, whichever app the endpoint belongs to: the same checks, the same
errors, the same signals. This package has that common part, and the apps' views build on it.

**What it provides**

- :mod:`~smarter.apps.core.platform.api.token_authentication` authenticates a request with a Smarter API key. Start
  there. :mod:`~smarter.apps.core.platform.api.signals` has the signals that it sends.
- :mod:`~smarter.apps.core.platform.api.helpers` has the permission classes, and the base classes of the public views.
- :mod:`~smarter.apps.core.platform.api.contract` has the mixin of the list views whose JSON follows a published
  schema.
- :mod:`~smarter.apps.core.platform.api.parsers` reads a request body that is written in YAML, as a manifest is.
- :mod:`~smarter.apps.core.platform.api.namespaces` has the names under which Django finds the API's URLs.

**Where the rest is**

- The base classes of the views that need the request's user, user profile and account are in
  :mod:`smarter.apps.core.account.api.token_authentication_helpers`.
- The API key itself, :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, and the middleware that authenticates a
  request before it reaches a view, are in :mod:`smarter.apps.core.drf`.
- The serializer that converts field names to camelCase is in :mod:`smarter.lib.django.camel_case_serializer`, and the
  rate limits are in :mod:`smarter.lib.django.throttling`.
"""
