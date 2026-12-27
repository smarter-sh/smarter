"""
Ownership and sharing: the base class of the resources that belong to a user, and the queries that respect it.

Most things that people create in Smarter belong to someone: Jane's chatbot, the database connection that the IT
department maintains, a student's API key. Who the owner is decides who may change the resource, and together with its
``sharing`` and the account tree (ADR-036), who may use it. This package applies these rules in one place, so that each
kind of resource doesn't have its own.

**What it provides**

- :class:`MetaDataWithOwnershipModel`: the abstract base class of the owned kinds, e.g. ``LLMClient``, ``Secret`` and
  ``Proxy``. It adds the owner, the sharing, cached lookups, and :meth:`~MetaDataWithOwnershipModel.clone`.
- :class:`SmarterQuerySetWithPermissions`: the queries that return only what a user may read, or may manage.
- :class:`MetaDataWithOwnershipModelManager`: makes those queries available from each model's ``objects``.

**How it works**

A view lists the Secrets that a user may see with one call::

    Secret.objects.with_read_permission_for(request.user)

For each of the user's UserProfiles, the queryset finds the accounts whose resources that profile's account may read,
and keeps the rows that those accounts own. Finally, the model's
:meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.restrict_readable` removes
the private rows of other users.

**Rules**

- Use :meth:`~SmarterQuerySetWithPermissions.with_read_permission_for` to show or use a resource, and
  :meth:`~SmarterQuerySetWithPermissions.with_ownership_permission_for` to change or delete it.
- A plain ``filter()`` or ``get()`` checks nothing. Its caller is responsible for the permissions.
- A name is unique for one owner, not for an account: two users of one account may each have a ``support_bot``.

**The modules**

- :mod:`~smarter.apps.core.account.models.metadata_with_ownership.lookups`: the cached lookups by name and owner, which
  the model inherits.
- :mod:`~smarter.apps.core.account.models.metadata_with_ownership.managers`: each model's ``objects``.
- :mod:`~smarter.apps.core.account.models.metadata_with_ownership.model`: the class that a model extends. Start here.
- :mod:`~smarter.apps.core.account.models.metadata_with_ownership.querysets`: what a user may read, and may manage.
- :mod:`~smarter.apps.core.account.models.metadata_with_ownership.sharing`: the owner, and private and shared resources,
  which the model inherits.

Import the names from the package, which exports them all.
"""

from .managers import MetaDataWithOwnershipModelManager
from .model import MetaDataWithOwnershipModel
from .querysets import SmarterQuerySetWithPermissions

__all__ = [
    "MetaDataWithOwnershipModel",
    "MetaDataWithOwnershipModelManager",
    "SmarterQuerySetWithPermissions",
]
