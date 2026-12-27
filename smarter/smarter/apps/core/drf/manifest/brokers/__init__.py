"""
The broker of the kind ``SmarterAuthToken``, which carries out the ``smarter`` CLI's commands on API keys.

A broker is the class that knows what ``apply``, ``get``, ``delete`` and the other commands mean for one kind of
resource. The app has one,
:class:`~smarter.apps.core.drf.manifest.brokers.auth_token.SAMSmarterAuthTokenBroker`, in
:mod:`~smarter.apps.core.drf.manifest.brokers.auth_token`. :class:`~smarter.apps.core.drf.apps.DrfConfig` registers it,
so that the API can find it by its kind.
"""
