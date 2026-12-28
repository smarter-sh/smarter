# pylint: disable=W0613,C0115
"""
The Provider app's signals: verifications, a Provider's changes of state, embeddings and billing.

- ``provider_verification_requested`` and ``model_verification_requested`` ask for a verification. The app's receivers
  (:mod:`smarter.apps.backoffice.provider.receivers`) queue its Celery task. The ``_success`` and ``_failure`` signals
  report its result;
- ``provider_activated`` and the others of each pair, e.g. ``provider_suspended`` and ``provider_unsuspended``, are sent
  by the ``Provider`` model when its state changes, and logged by the receivers;
- ``embed_started``, ``embed_success`` and ``embed_failed`` describe an embedding of a vectorstore's texts by a
  Provider. Their receivers log them;
- ``provider_billing_read`` and ``provider_billing_failed`` report a read of what a Provider's vendor billed, from its
  usage and cost api.
"""

from django.dispatch import Signal

model_verification_requested = Signal()
"""
Signal sent to request the verification of a Provider's model.

Its receiver queues the Celery task.

**Arguments**

- ``sender``: The ``ProviderModel`` class.
- ``instance``: The ProviderModel to verify.
"""

model_verification_success = Signal()
"""
Signal sent when one check of a Provider's model, or the model's whole verification, passes.

**Arguments**

- ``sender``: The ``ProviderModelVerification`` class for one check, or ``ProviderModel`` for the whole verification.
- ``provider_model_verification``: The check's ProviderModelVerification. Only for one check.
- ``provider_model``: The ProviderModel. Only for the whole verification.
"""

model_verification_failure = Signal()
"""
Signal sent when one check of a Provider's model, or the model's whole verification, fails.

**Arguments**

- ``sender``: The ``ProviderModelVerification`` class for one check, or ``ProviderModel`` for the whole verification.
- ``provider_model_verification``: The check's ProviderModelVerification. Only for one check.
- ``provider_model``: The ProviderModel. Only for the whole verification.
"""

provider_verification_requested = Signal()
"""
Signal sent to request the verification of a Provider.

Its receiver queues the Celery task.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider to verify.
"""

provider_verification_success = Signal()
"""
Signal sent when one check of a Provider, or the Provider's whole verification, passes.

**Arguments**

- ``sender``: The ``ProviderVerification`` class for one check, or ``Provider`` for the whole verification.
- ``provider_verification``: The check's ProviderVerification. Only for one check.
- ``provider``: The Provider. Only for the whole verification.
"""

provider_verification_failure = Signal()
"""
Signal sent when one check of a Provider, or the Provider's whole verification, fails.

**Arguments**

- ``sender``: The ``ProviderVerification`` class for one check, or ``Provider`` for the whole verification.
- ``provider_verification``: The check's ProviderVerification. Only for one check.
- ``provider``: The Provider. Only for the whole verification.
"""

provider_suspended = Signal()
"""
Signal sent when a Provider is suspended.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_unsuspended = Signal()
"""
Signal sent when a Provider is no longer suspended.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_deprecated = Signal()
"""
Signal sent when a Provider is deprecated.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_undeprecated = Signal()
"""
Signal sent when a Provider is no longer deprecated.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_activated = Signal()
"""
Signal sent when a Provider is activated.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_deactivated = Signal()
"""
Signal sent when a Provider is deactivated.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_flagged = Signal()
"""
Signal sent when a Provider is flagged for review.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

provider_unflagged = Signal()
"""
Signal sent when a Provider is no longer flagged.

**Arguments**

- ``sender``: The ``Provider`` class.
- ``instance``: The Provider.
"""

embed_started = Signal()
"""
Signal sent when an embedding of a Vectorstore's texts starts.

**Arguments**

- ``sender``: The class that embeds the texts.
- ``backend``: The SmarterVectorstoreBackend that stores the vectors.
- ``provider``: The Provider whose model embeds the texts.
- ``user_profile``: The UserProfile of the user who embeds them.

.. code-block:: python

    embed_started.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

embed_success = Signal()
"""
Signal sent when an embedding of a Vectorstore's texts succeeds.

**Arguments**

- ``sender``: The class that embeds the texts.
- ``backend``: The SmarterVectorstoreBackend that stores the vectors.
- ``provider``: The Provider whose model embeds the texts.
- ``user_profile``: The UserProfile of the user who embeds them.

.. code-block:: python

    embed_success.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

embed_failed = Signal()
"""
Signal sent when an embedding of a Vectorstore's texts fails.

**Arguments**

- ``sender``: The class that embeds the texts.
- ``backend``: The SmarterVectorstoreBackend that stores the vectors.
- ``provider``: The Provider whose model embeds the texts.
- ``user_profile``: The UserProfile of the user who embeds them.

.. code-block:: python

    embed_failed.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

provider_billing_read = Signal()
"""
Signal sent when Smarter reads, from its vendor's usage and cost api, what a Provider was billed.

A result that comes from the cache sends nothing.

**Arguments**

- ``provider``: The Provider.
- ``vendor``: The vendor whose api was read, e.g. ``openai`` or ``anthropic``.
- ``start``: The first day of the range, a date.
- ``end``: The last day of the range, a date.

.. code-block:: python

    provider_billing_read.send(sender=cached_billed_usage, provider=provider, vendor="openai", start=start, end=end)
"""

provider_billing_failed = Signal()
"""
Signal sent when Smarter can't read what a Provider's vendor billed.

Either the Provider has no admin API key, or its vendor is one whose billing Smarter can't read, or the vendor refused
the request or failed.

**Arguments**

- ``provider``: The Provider.
- ``vendor``: The vendor, or an empty string when it is one whose billing Smarter can't read.
- ``error``: The error's message.

.. code-block:: python

    provider_billing_failed.send(sender=read_billing, provider=provider, vendor="openai", error=str(e))
"""
