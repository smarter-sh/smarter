"""
The serializers of the API Keys app, which convert API keys into the JSON that the web console displays.

There is one, in :mod:`~smarter.apps.core.drf.serializers.authtoken`, for the rows of the API key list. It is built on
:class:`~smarter.lib.django.camel_case_serializer.SmarterCamelCaseSerializer`, the base of every app's serializers,
which converts the field names to camelCase.

Two other parts of the app don't use it. The API key manager has a contract of its own,
:mod:`smarter.apps.core.drf.api.web.contract`, and ``smarter get`` uses the smaller serializer of the manifest broker.
"""
