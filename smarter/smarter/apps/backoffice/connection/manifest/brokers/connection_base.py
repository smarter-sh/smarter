# pylint: disable=W0718
"""
The broker that the brokers of both kinds of connection extend.

ApiConnections and SqlConnections have the same ``metadata`` and ``status``, and differ in their ``spec``.
:class:`SAMConnectionBaseBroker` builds the sections that are the same, so that
:class:`~smarter.apps.backoffice.connection.manifest.brokers.api_connection.SAMApiConnectionBroker` and
:class:`~smarter.apps.backoffice.connection.manifest.brokers.sql_connection.SAMSqlConnectionBroker` contain only what is
specific to their kind.
"""

from typing import Optional, Type, TypeVar

from django.http import HttpRequest

from smarter.apps.backoffice.connection.manifest.models.common.connection.metadata import (
    SAMConnectionCommonMetadata,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.status import (
    SAMConnectionCommonStatus,
)
from smarter.apps.backoffice.connection.models import ConnectionBase
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.common.utils import smarter_build_absolute_uri
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import SAMBrokerNotReadyError
from smarter.lib.typing import required

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

ConnectionT = TypeVar("ConnectionT", bound=ConnectionBase)
"""The Django model of a broker's connection, e.g. ``SqlConnection``."""


class SAMConnectionBaseBroker(AbstractBroker[ConnectionT, ConnectionT]):
    """
    What the brokers of ApiConnections and SqlConnections have in common.

    It builds the ``metadata`` and ``status`` sections of a manifest from a connection, which are the same for both
    kinds, and discards the connection's cached copy after a change. The ``spec`` differs, so each subclass builds its
    own, and defines :attr:`connection`, :attr:`ORMModelClass` and the commands.

    .. code-block:: python

        class SAMSqlConnectionBroker(SAMConnectionBaseBroker[SqlConnection]):

            @property
            def ORMModelClass(self) -> Type[SqlConnection]:
                return SqlConnection
    """

    _connection: Optional[ConnectionBase] = None
    """The connection that the broker has found or created, or None.

    Read :attr:`connection` instead.
    """

    _sam_connection_metadata: Optional[SAMConnectionCommonMetadata] = None
    """The most recent result of :meth:`sam_connection_metadata`."""

    _sam_connection_status: Optional[SAMConnectionCommonStatus] = None
    """The most recent result of :meth:`sam_connection_status`."""

    def connection_init(self) -> None:
        """Forget the connection, its metadata and its status, so that the broker can be used for another connection."""
        self._connection = None
        self._sam_connection_metadata = None
        self._sam_connection_status = None

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name and the instance's id, formatted for the log.

        :returns: The formatted class name.
        """
        return self.formatted_text(f"{SAMConnectionBaseBroker.__name__}[{id(self)}]")

    @property
    def ORMModelClass(self) -> Type[ConnectionT]:
        """
        Return the Django model of the connection.

        Each subclass implements it.

        :returns: The model.
        :raises NotImplementedError: Always, in this class.
        """
        raise NotImplementedError(f"{self.formatted_class_name}.ORMModelClass must be implemented in the subclass.")

    @property
    def connection(self) -> Optional[ConnectionT]:
        """
        Return the connection that the broker manages.

        Each subclass implements it.

        :returns: The connection, or None if there is none.
        :raises NotImplementedError: Always, in this class.
        """
        raise NotImplementedError(f"{self.formatted_class_name}.connection must be implemented in the subclass.")

    def sam_connection_metadata(self) -> Optional[SAMConnectionCommonMetadata]:
        """
        Build the ``metadata`` section of the manifest from the connection.

        :returns: The section, or None if the broker has no connection.
        """
        if self.connection:
            self._sam_connection_metadata = SAMConnectionCommonMetadata(
                name=self.connection.name,
                description=self.connection.description,
                version=self.connection.version,
                tags=self.connection.tags_list if self.connection.tags else None,
                annotations=self.connection.annotations,
            )
        return self._sam_connection_metadata

    def sam_connection_status(self) -> Optional[SAMConnectionCommonStatus]:
        """
        Build the ``status`` section of the manifest from the connection: its account, record locator and dates.

        ``username`` is that of the account's administrator, not of the connection's owner.

        :returns: The section, or None if the broker has no connection.
        :raises SAMBrokerNotReadyError: If the account has no administrator.
        """
        if self.connection:
            admin = get_cached_admin_user_for_account(account=self.connection.user_profile.cached_account)
            if not admin:
                raise SAMBrokerNotReadyError(
                    f"Admin user not found for account {self.connection.user_profile.cached_account.account_number}. Cannot retrieve connection status.",
                    thing=self.thing,
                    command=SmarterJournalCliCommands.GET,
                )
            self._sam_connection_status = SAMConnectionCommonStatus(
                account_number=required(
                    self.connection.user_profile.cached_account.account_number, "connection.account.account_number"
                ),
                username=admin.username,
                recordLocator=self.connection.record_locator,
                created=required(self.connection.created_at, "connection.created_at"),
                modified=required(self.connection.updated_at, "connection.updated_at"),
            )
        return self._sam_connection_status

    def cache_invalidations(self) -> None:
        """
        Discard the cached copy of the connection.

        Call it after every change to the connection.

        It uses the connection that the broker has already found. Reading :attr:`connection` could create a deleted
        ApiConnection again, from the manifest.
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        # self.connection would create a deleted connection again, from the manifest.
        connection = self._connection
        if connection:
            ModelClass = self.ORMMetaModelClass
            ModelClass.get_cached_object(invalidate=True, pk=connection.pk)  # type: ignore
        return super().cache_invalidations()

    def apply(self, request: HttpRequest, *args, **kwargs) -> Optional[SmarterJournaledJsonResponse]:
        """
        Copy the manifest's metadata, sharing and tags to the connection, and save it if anything changed.

        Both subclasses override this method, because they save the metadata and the ``spec`` together.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: None.
        :raises SAMBrokerNotReadyError: If the broker has no user, manifest or connection.
        :raises SAMBrokerPermissionError: If the user may not change the connection.
        """
        logger.info(
            "called with request: %s",
            smarter_build_absolute_uri(request=request),
        )
        if not self.user:
            raise SAMBrokerNotReadyError(
                f"Authenticated user not found in request. Cannot apply manifest for {self.kind} broker.",
                thing=self.thing,
                command=SmarterJournalCliCommands.APPLY,
            )
        if not isinstance(self.manifest, self.SAMModelClass):
            raise SAMBrokerNotReadyError(
                f"Manifest not loaded. Cannot apply manifest for {self.kind} broker.",
                thing=self.thing,
                command=SmarterJournalCliCommands.APPLY,
            )

        self.verify_ownership(self.connection, SmarterJournalCliCommands.APPLY)

        # update the common meta fields
        data = self.manifest.metadata.model_dump()
        data = self.to_snake_case(data)
        if not isinstance(data, dict):
            raise SAMBrokerNotReadyError(
                f"Manifest is not ready for {self.kind} broker. Cannot apply because data is not a dict. Got {type(data)}. manifest: {self.manifest.model_dump() if self.manifest else None}",
                thing=self.thing,
                command=SmarterJournalCliCommands.APPLY,
            )
        tags = data.pop("tags", None)
        data.update(self.manifest_sharing())

        if self.connection is None:
            raise SAMBrokerNotReadyError(
                f"Connection not found for {self.kind} broker. Cannot apply.",
                thing=self.thing,
                command=SmarterJournalCliCommands.APPLY,
            )

        # Update metadata fields if they exist in data
        # {'name': 'test4818ca5097adb299', 'description': 'new description', 'version': '1.0.0', 'tags': None, 'annotations': None}
        updated = False
        for key, value in data.items():
            if hasattr(self.connection, key) and getattr(self.connection, key) != value:
                setattr(self.connection, key, value)
                logger.info("updating %s to %s", key, value)
                updated = True
        if updated:
            self.connection.save()
            self.cache_invalidations()

        if tags is not None:
            self.connection.tags.set(tags)
        return None
