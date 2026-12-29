"""
The signals that the vectorstore app sends when a vectorstore or a document changes state.

:class:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService` sends them, and
:mod:`smarter.apps.backoffice.vectorstore.receivers` logs them. Connect a receiver to act on an event, e.g. to notify
the owner of a document that could not be loaded.
"""

from django.dispatch import Signal

vectorstore_deployed = Signal()
"""
Sent when a deploy has created a vectorstore's infrastructure, before its database is ready.

Its receivers are given:

- ``vectorstore``: the :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreMeta`.
"""

vectorstore_destroyed = Signal()
"""
Sent when a vectorstore's database, with its data, has been destroyed.

Its receivers are given:

- ``vectorstore``: the :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreMeta`.
"""

vectorstore_status_changed = Signal()
"""
Sent when a vectorstore's status changes.

Its receivers are given:

- ``vectorstore``: the :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreMeta`.
- ``previous``: its previous status.
- ``status``: its new status, e.g. ready or failed.
- ``message``: the reason, e.g. an error's message, or an empty string.
"""

document_loaded = Signal()
"""
Sent when a document's chunks have been loaded into its vectorstore.

Its receivers are given:

- ``document``: the :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreDocument`.
"""

document_load_failed = Signal()
"""
Sent when a document could not be loaded.

Its receivers are given:

- ``document``: the :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreDocument`.
- ``error``: the error's message.
"""
