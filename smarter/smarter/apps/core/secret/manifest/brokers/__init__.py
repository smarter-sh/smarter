"""
The broker of the kind ``Secret``, which carries out the ``smarter`` CLI's commands on credentials.

A broker is the class that knows what ``apply``, ``get``, ``describe`` and ``delete`` mean for one kind of resource.
The app has one, :class:`~smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker`, in
:mod:`~smarter.apps.core.secret.manifest.brokers.secret`. :class:`~smarter.apps.core.secret.apps.SecretConfig`
registers it, so that the API can find it by its kind.
"""
