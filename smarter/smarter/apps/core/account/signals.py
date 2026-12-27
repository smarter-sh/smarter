"""
The signals of the Account app: the events that other modules can react to.

A signal separates the code that detects an event from the code that responds to it. For example, saving a new
:class:`~smarter.apps.core.account.models.Charge` sends ``new_charge_created``, and the model has no knowledge of
budgets: :func:`~smarter.apps.core.account.receivers.new_charge_created_receiver` receives the signal, and evaluates the
budgets of the charged resource.

**What it provides**

- **Users and accounts**: ``new_user_created``, ``account_left`` and ``account_admin_granted``.
- **Charges**: ``new_charge_created``, and ``charge_authorized`` and ``charge_declined``, which
  :func:`~smarter.apps.core.account.models.budget.charge_authorization` sends before the platform spends on a resource.
- **Budgets**: ``budget_warning``, ``budget_exceeded`` and ``budget_released``, which
  :class:`~smarter.apps.core.account.models.budget.ResourceConstraint` sends when it is evaluated.
- **Data exports**: ``data_export_started``, ``data_export_succeeded`` and ``data_export_failed``.
- **Caching**: ``cache_invalidate``, sent when a user's cached data is out of date.

The string below each signal documents the arguments that its receivers get.
:mod:`~smarter.apps.core.account.receivers` has a receiver for every one of them.
"""

from django.dispatch import Signal

new_user_created = Signal()
"""
Sent when a user's profile in an account is first saved.

:class:`~smarter.apps.core.account.models.UserProfile` sends it for every new profile, so an existing user who joins
another account sends it again.

- ``user_profile`` (``UserProfile``): the new profile.
"""

new_charge_created = Signal()
"""
Sent when a new charge is saved, after the row is written.

Its receiver evaluates the budgets of the charged resource. A change to an existing charge doesn't send it.

- ``charge`` (``Charge``): the new charge.
"""

cache_invalidate = Signal()
"""
Sent when a user's cached data is out of date, so that each app can clear what it cached for them.

The SAM brokers send it after they change a resource, and this app sends it when a User is saved.

- ``user_profile`` (``UserProfile``): the profile whose cached data is out of date.
"""

charge_authorized = Signal()
"""
Sent when no budget forbids charges to a resource, before the platform spends on it.

:func:`~smarter.apps.core.account.models.budget.charge_authorization` sends it once for each resource that it checks.
No charge exists at this point.

- ``record_locator`` (``str``): the record locator of the resource.
- ``charge`` (``Optional[str]``): the ``on_behalf_of`` value that the caller gave. Despite its name, it isn't a
  ``Charge``.
"""

charge_declined = Signal()
"""
Sent when a budget's lock refuses charges to a resource.

:func:`~smarter.apps.core.account.models.budget.charge_authorization` sends it just before it raises
``SmarterBudgetExceededError``.

- ``record_locator`` (``str``): the record locator of the locked resource.
- ``charge`` (``Optional[str]``): the ``on_behalf_of`` value that the caller gave. Despite its name, it isn't a
  ``Charge``.
"""

budget_warning = Signal()
"""
Sent when a resource's spending reaches its budget's warning threshold, at most once per billing period.

- ``resource_constraint`` (``ResourceConstraint``): the budget, as it is attached to the resource.
- ``actual`` (``Decimal``): the resource's spending, in the budget's unit: USD or tokens.
- ``limit`` (``Decimal``): the limit whose threshold was reached.
"""

budget_exceeded = Signal()
"""
Sent when a resource's spending reaches a limit of its budget.

A budget that blocks sends it when the resource is locked. A budget that only warns sends it once per billing period.

- ``resource_constraint`` (``ResourceConstraint``): the budget, as it is attached to the resource.
- ``lock`` (``Optional[ResourceLock]``): the lock that now refuses charges, or None if the budget only warns.
- ``reason`` (``str``): a sentence that names the limit that was reached.
- ``actual`` (``Decimal``): the resource's spending, in the budget's unit: USD or tokens.
- ``limit`` (``Decimal``): the limit that was reached.
"""

budget_released = Signal()
"""
Sent when a budget's evaluation removes a resource's lock, e.g. at the end of the billing period.

- ``resource_constraint`` (``ResourceConstraint``): the budget, as it is attached to the resource.
"""

data_export_started = Signal()
"""
Sent when a user starts a data export, with Download My Data in the web console's user menu.

The Celery task that builds the export is queued once the transaction commits.

- ``export`` (``DataExport``): the new export.
"""

data_export_succeeded = Signal()
"""
Sent when a data export is in private storage, and its download link was emailed to the user.

- ``export`` (``DataExport``): the export.
"""

data_export_failed = Signal()
"""
Sent when a data export fails at any step.

The export's row records the error, and the user may start another export.

- ``export`` (``DataExport``): the export.
- ``error`` (``str``): the message of the exception.
"""

account_left = Signal()
"""
Sent when a user has left an account, after everything that they owned there was deleted.

It has ids rather than objects, because the user's profile in the account no longer exists.

- ``user_id`` (``int``): the user's id.
- ``account_id`` (``int``): the account's id.
"""

account_admin_granted = Signal()
"""
Sent when a user is made an administrator of an account.

- ``user_profile`` (``UserProfile``): the user's profile in the account.
"""
