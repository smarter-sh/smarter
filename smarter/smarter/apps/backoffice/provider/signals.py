# pylint: disable=W0613,C0115
"""
The Provider app's Django signals: a Provider's and a model's verification, a Provider's changes of state, and embeddings.

- ``provider_verification_requested`` and ``model_verification_requested`` ask for a verification. The app's
  receivers (:mod:`smarter.apps.backoffice.provider.receivers`) queue its Celery task. The ``_success`` and
  ``_failure`` signals report its result;
- ``provider_activated`` and the others of each pair, e.g. ``provider_suspended`` and ``provider_unsuspended``, are
  sent by the ``Provider`` model when its state changes, and logged by the receivers;
- ``embed_started``, ``embed_success`` and ``embed_failed`` describe an embedding of a vectorstore's texts by a
  Provider. Their receivers log them;
- ``provider_billing_read`` and ``provider_billing_failed`` report a read of what a Provider's vendor billed, from its
  usage and cost api.
"""

from django.dispatch import Signal

model_verification_requested = Signal()
model_verification_success = Signal()
model_verification_failure = Signal()

provider_verification_requested = Signal()
provider_verification_success = Signal()
provider_verification_failure = Signal()

provider_suspended = Signal()
provider_unsuspended = Signal()

provider_deprecated = Signal()
provider_undeprecated = Signal()

provider_activated = Signal()
provider_deactivated = Signal()

provider_flagged = Signal()
provider_unflagged = Signal()

embed_started = Signal()
"""
Signal sent when embedding starts.

Arguments:
    sender (type): The sender of the signal, typically the class initiating the embedding.
    backend (SmarterVectorstoreBackend): The backend being used for embedding.
    provider (Provider): The provider associated with the vectorstore.
    user_profile (UserProfile): The profile of the user associated with the embedding.

Example::

    embed_started.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

embed_success = Signal()
"""
Signal sent when embedding completes successfully.

Arguments:
    sender (type): The sender of the signal, typically the class initiating the embedding.
    backend (SmarterVectorstoreBackend): The backend being used for embedding.
    provider (Provider): The provider associated with the vectorstore.
    user_profile (UserProfile): The profile of the user associated with the embedding.

Example::

    embed_success.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

embed_failed = Signal()
"""
Signal sent when embedding fails.

Arguments:
    sender (type): The sender of the signal, typically the class initiating the embedding.
    backend (SmarterVectorstoreBackend): The backend being used for embedding.
    provider (Provider): The provider associated with the vectorstore.
    user_profile (UserProfile): The profile of the user associated with the embedding.

Example::

    embed_failed.send(sender=self.__class__, backend=backend, provider=provider, user_profile=user_profile)
"""

provider_billing_read = Signal()
"""
Signal sent when Smarter reads what a Provider's vendor billed over a range of days, from the vendor's usage and cost.

api, with the Provider's admin key. A cached read sends nothing.

Arguments:
    provider (Provider): The Provider.
    vendor (str): The vendor whose api was read, e.g. ``openai`` or ``anthropic``.
    start (date): The range's first day.
    end (date): The range's last day.

Example::

    provider_billing_read.send(sender=cached_billed_usage, provider=provider, vendor="openai", start=start, end=end)
"""

provider_billing_failed = Signal()
"""
Signal sent when what a Provider's vendor billed can't be read: the Provider has no admin key or vendor that Smarter.

can read, or the vendor refused or failed.

Arguments:
    provider (Provider): The Provider.
    vendor (str): The vendor, or an empty string when Smarter can't read the Provider's billing.
    error (str): The error's message.

Example::

    provider_billing_failed.send(sender=read_billing, provider=provider, vendor="openai", error=str(e))
"""
