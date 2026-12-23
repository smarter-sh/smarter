"""
What every app uses of the api, whichever layer it is in.

- :mod:`~smarter.apps.core.platform.api.namespaces`: the api's url namespaces.
- :mod:`~smarter.apps.core.platform.api.token_authentication`: authentication with a Smarter API key, and
  :mod:`~smarter.apps.core.platform.api.signals`, its signals.
- :mod:`~smarter.apps.core.platform.api.token_authentication_helpers` and
  :mod:`~smarter.apps.core.platform.api.helpers`: the base classes and permissions of the api's views.
- :mod:`~smarter.apps.core.platform.api.contract`: the mixin of the list views whose responses are contract models.
- :mod:`~smarter.apps.core.platform.api.parsers`: the api's YAML parser.

The serializer that camel-cases its fields and the api's rate limits are framework code, which depends on no app:
:mod:`smarter.lib.django.camel_case_serializer` and :mod:`smarter.lib.django.throttling`.

The API keys themselves, :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, are the drf app's, which is built
on the account app, so these modules look the model up by name.
"""
