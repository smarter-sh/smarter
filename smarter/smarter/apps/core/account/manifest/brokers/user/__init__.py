"""
The broker of User manifests.

:class:`SAMUserBroker` combines the classes of this package, each of which holds one part of the broker:

    - ``identity``: its state, and the User that it brokers.
    - ``conversion``: converting between the manifest and the Django ORM.
    - ``authority``: who may change a user and its memberships, and applying them.
    - ``dependencies``: the resources that a User owns, and those that it uses.
    - ``commands``: the smarter cli's commands.
    - ``common``: the constants and the error class that these modules share.

Each class extends the one before it, in this order.
"""

from smarter.apps.core.account.manifest.brokers.user.commands import UserBrokerCommands
from smarter.apps.core.account.manifest.brokers.user.common import SAMUserBrokerError


class SAMUserBroker(UserBrokerCommands):
    """
    Smarter API User Manifest Broker.

    This class manages the lifecycle of Smarter API User manifests, including loading, validating, parsing, and mapping them to Django ORM models and Pydantic models for serialization and deserialization.

    **Responsibilities:**
      - Load and validate Smarter API YAML User manifests.
      - Parse manifests and initialize the corresponding Pydantic model (`SAMUser`).
      - Interact with Django ORM models representing user manifests.
      - Create, update, delete, and query Django ORM models.
      - Transform Django ORM models into Pydantic models for serialization/deserialization.

    **Example Usage:**

      .. code-block:: python

         broker = SAMUserBroker()
         manifest = broker.manifest
         if manifest:
             print(manifest.apiVersion, manifest.kind)

    .. warning::

       If the manifest data or its metadata is missing, the manifest may not be initialized and `None` may be returned.

    .. seealso::

       - `SAMUser` (Pydantic model)
       - Django ORM models: `User`, `AccountContact`, `UserProfile`

    .. todo::

       Make the maximum results for list operations configurable via `smarter_settings`.
    """


__all__ = ["SAMUserBroker", "SAMUserBrokerError"]
