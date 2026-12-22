"""
The broker of Account manifests.

:class:`SAMAccountBroker` combines the classes of this package, each of which holds one part of the broker:

    - ``identity``: its state, and the Account that it brokers.
    - ``conversion``: converting between the manifest and the Django ORM.
    - ``authority``: applying an account's number.
    - ``dependencies``: the resources that belong to an Account, and those that it uses.
    - ``commands``: the smarter cli's commands.
    - ``common``: the constants, the serializer and the error class that these modules share.

Each class extends the one before it, in this order.
"""

from smarter.apps.core.account.manifest.brokers.account.commands import (
    AccountBrokerCommands,
)
from smarter.apps.core.account.manifest.brokers.account.common import (
    SAMAccountBrokerError,
)


class SAMAccountBroker(AccountBrokerCommands):
    """
    Handles Smarter API Account Manifest operations, including loading, validating, and parsing YAML manifests, and mapping them to Django ORM and Pydantic models.

    This broker transforms between Django ORM and Pydantic models, ensuring data consistency for serialization and API responses.

    This broker is responsible for:
        - Loading and validating Smarter API Account manifests.
        - Initializing the corresponding Pydantic model from manifest data.
        - Creating, updating, deleting, and querying Django ORM models representing account manifests.
        - Transforming Django ORM models into Pydantic models for serialization and deserialization.

    :param _manifest: The current manifest instance (`SAMAccount`), if loaded.
    :type _manifest: Optional[SAMAccount]
    :param _pydantic_model: The Pydantic model class used for manifests.
    :type _pydantic_model: Type[SAMAccount]
    :param _account: The Django ORM `Account` instance associated with the manifest.
    :type _account: Optional[Account]

    .. note::

        The manifest must be explicitly initialized with manifest data, typically using ``**data`` from the client's manifest data.

    .. warning::

        If the manifest data or its metadata is missing, or if the account is not set, the manifest will not be initialized and may return ``None`` or raise an exception.

    **Example usage**::

        broker = SAMAccountBroker()
        manifest = broker.manifest
        if manifest:
            print(manifest.apiVersion, manifest.kind)

    .. seealso::

        - :class:`SAMAccount`
        - :class:`Account`
        - :class:`SAMAccountMetadata`
        - :class:`SAMAccountSpec`

    .. versionadded:: 1.0.0

        Initial implementation of the Smarter API Account Manifest Broker.
    """


__all__ = ["SAMAccountBroker", "SAMAccountBrokerError"]
