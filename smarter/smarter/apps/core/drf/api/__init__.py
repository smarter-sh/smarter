"""
The HTTP APIs of the API Keys app, which people use to manage their API keys.

There is one, :mod:`~smarter.apps.core.drf.api.web`, which serves the web console. The app has no REST API of its own:
``smarter get``, ``smarter apply`` and the other commands reach an API key through its manifest broker,
:mod:`smarter.apps.core.drf.manifest.brokers.auth_token`. The code that authenticates a request with an API key isn't
here either, but in :mod:`smarter.apps.core.platform.api.token_authentication`.
"""
