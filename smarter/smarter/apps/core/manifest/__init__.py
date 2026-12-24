"""
The SAM engine: the base classes of every SAM kind's manifest models and broker.

:class:`~smarter.apps.core.manifest.models.AbstractSAMBase` validates a manifest, and
:class:`~smarter.apps.core.manifest.broker.AbstractBroker` maps it to and from the Django ORM and implements the
cli's commands. Every resource is owned by a user, so the engine is built on the account app. Each kind's own
models and broker live in the app that owns the kind, above this one. SAM's vocabulary, which needs no app, e.g.
parsing, keys, enums and errors, is in :mod:`smarter.lib.manifest`.
"""
