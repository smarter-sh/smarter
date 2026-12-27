"""
The brokers of API keys, which carry out the ``smarter`` CLI's commands on manifests of the kind ``AuthToken``.

A broker is the class that knows what ``apply``, ``get``, ``delete`` and the other commands mean for one kind of
resource. :class:`~smarter.apps.core.drf.manifest.brokers.auth_token.SAMAuthTokenBroker` is the broker of ``AuthToken``.
:class:`~smarter.apps.core.drf.manifest.brokers.smarter_auth_token.SAMSmarterAuthTokenBroker` is that of the kind's
deprecated name, ``SmarterAuthToken``. :class:`~smarter.apps.core.drf.apps.DrfConfig` registers both, so that the API can
find them by their kinds.
"""
