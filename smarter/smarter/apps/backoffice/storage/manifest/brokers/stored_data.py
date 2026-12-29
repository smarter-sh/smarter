# pylint: disable=W0718
"""
Shared implementation of the brokers for Database and FileStore manifests (ADR-054).

The two kinds have the same configuration, a size limit and a lifecycle, and the same life span: applying a manifest
provisions the storage, and deleting the resource deletes its data. :class:`SAMStoredDataBroker` implements this common
behavior. The concrete brokers, in the ``database`` and ``file_store`` modules of this package, declare their models and
add the status fields and dependencies that are specific to their kind.
"""

import datetime
from typing import Any, ClassVar, Generic, Optional, TypeVar

from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone

from smarter.apps.backoffice.storage.manifest.models.common import SAMStorageLifecycle
from smarter.apps.backoffice.storage.models import Database, FileStore, StoredData
from smarter.apps.backoffice.storage.provide import provide
from smarter.apps.backoffice.storage.tasks.queue import (
    queue_measure_storage,
    queue_record_storage_use,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    memoized_dependencies,
)
from smarter.apps.core.manifest.models import AbstractSAMBase, AbstractSAMMetadataBase
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType, required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MANIFEST_LOGGING])

MAX_RESULTS = 1000
"""The maximum number of resources that :meth:`SAMStoredDataBroker.get` returns."""

StoredT = TypeVar("StoredT", Database, FileStore)
"""The Django model of the broker's kind."""


class SAMStoredDataBrokerError(SAMBrokerError):
    """Base exception for the brokers of Database and FileStore manifests."""

    @property
    def get_formatted_err_message(self):
        """The heading of the error message."""
        return f"Smarter API {self.thing} Manifest Broker Error"


def lifecycle_fields(lifecycle: SAMStorageLifecycle) -> SmarterDictType:
    """
    Convert the lifecycle of a manifest to the corresponding Django model fields.

    :param lifecycle: The manifest's ``spec.config.lifecycle``.
    :returns: The field values, keyed by field name.
    """
    if lifecycle.keepForever:
        choice = StoredData.LifecycleChoices.FOREVER
    elif lifecycle.deleteOn is not None:
        choice = StoredData.LifecycleChoices.DATE
    else:
        choice = StoredData.LifecycleChoices.UNUSED
    return {
        "lifecycle": choice.value,
        "unused_days": lifecycle.deleteAfterDaysUnused,
        "delete_on": lifecycle.deleteOn,
    }


def manifest_lifecycle(stored: StoredData) -> SAMStorageLifecycle:
    """
    Convert the lifecycle of a Database or FileStore to its manifest representation.

    :param stored: The resource.
    :returns: The value for ``spec.config.lifecycle``.
    """
    keep_forever = True if stored.lifecycle == StoredData.LifecycleChoices.FOREVER else None
    return SAMStorageLifecycle(
        deleteAfterDaysUnused=stored.unused_days, deleteOn=stored.delete_on, keepForever=keep_forever
    )


class SAMStoredDataBroker(AbstractBroker[StoredT, StoredT], Generic[StoredT]):
    """
    Base class for the brokers of stored data, which implement the ``smarter`` CLI commands for their kind.

    It supports ``apply``, ``describe``, ``get`` and ``delete``. Applying a manifest saves the resource and provisions
    its storage, which a Celery worker does in the case of a Database. ``deploy``, ``undeploy`` and ``prompt`` are not
    applicable to stored data, and raise an error.
    """

    model: ClassVar[Any]
    """The Django model of the kind."""

    metadata_class: ClassVar[type[AbstractSAMMetadataBase]]
    """The Pydantic model of the manifest's metadata."""

    largest_limit_setting: ClassVar[str]
    """The name of the setting that defines the maximum limit, in megabytes, that a manifest may request."""

    _manifest: Optional[AbstractSAMBase] = None
    _stored: Optional[StoredT] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug("broker for %s %s is %s.", self.kind, self.name, self.ready_state)

    # -------------------------------------------------------------------------
    # manifest construction, and a hook for subclasses
    # -------------------------------------------------------------------------
    def manifest_dict(
        self, metadata: AbstractSAMMetadataBase, spec: SmarterDictType, status: Optional[SmarterDictType]
    ) -> SmarterDictType:
        """
        Build and validate a manifest of the broker's kind.

        :param metadata: The metadata.
        :param spec: The spec.
        :param status: The status fields, or None for a manifest without a status.
        :returns: The validated manifest, as a dict.
        """
        model = self._pydantic_model.model_validate(
            {
                "apiVersion": self.api_version,
                "kind": self.kind,
                "metadata": metadata.model_dump(),
                "spec": spec,
                "status": status,
            }
        )
        return model.model_dump()

    def status_fields(self, stored: StoredT) -> SmarterDictType:
        """
        Return the status fields that are specific to the broker's kind.

        Subclasses override this method to extend the status that both kinds share.

        :param stored: The resource.
        :returns: The fields, keyed by their names in the manifest. Empty by default.
        """
        return {}

    # -------------------------------------------------------------------------
    # properties
    # -------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        """Whether the broker is ready, which requires that it has either a manifest or an account."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.signals import broker_ready

        if self._ready:
            return self._ready
        if not super().ready:
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def stored(self) -> Optional[StoredT]:
        """
        The user's own resource with the broker's name, or None if it does not exist.

        This property never creates the resource. Only :meth:`apply` does.
        """
        if self._stored:
            return self._stored
        if not self.user_profile or not self.name:
            return None
        self._stored = self.model.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._stored

    @property
    def formatted_class_name(self) -> str:
        """The class name, formatted for logging."""
        return self.formatted_text(f"{type(self).__name__}[{id(self)}]")

    @property
    def manifest(self) -> Any:
        """The manifest, as a Pydantic model that is built from the manifest data, or None if there is none."""
        if self._manifest is None and self.manifest_data is not None:
            self._manifest = self._pydantic_model.model_validate(self.manifest_sections)
        return self._manifest

    @property
    def ORMModelClass(self) -> Any:
        """The Django model of the kind."""
        return self.model

    # -------------------------------------------------------------------------
    # conversion between the manifest and the Django ORM
    # -------------------------------------------------------------------------
    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to a dict of Django model fields.

        :returns: The field values, keyed by field name.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        config = self.manifest.spec.config
        retval = {**super().manifest_to_django_orm()}
        # the model stores each value of spec.config in its own column.
        retval.pop("config", None)
        retval["limit_mb"] = config.limitMb
        retval.update(lifecycle_fields(config.lifecycle))
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the resource to a manifest dict, including its status.

        :returns: The manifest, or None if the resource does not exist.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        stored = self.stored
        if not stored:
            return None
        metadata = self.metadata_class(
            name=stored.name,
            description=stored.description,
            version=stored.version,
            tags=stored.tags_list,
            annotations=stored.annotations,
        )
        spec = {
            "sharing": stored.sharing,
            "config": {"limitMb": stored.limit_mb, "lifecycle": manifest_lifecycle(stored).model_dump()},
        }
        status = {
            "accountNumber": required(self.account.account_number, "account.account_number"),
            "username": self.user_profile.user.username,
            "recordLocator": stored.record_locator,
            "created": required(stored.created_at, "created_at"),
            "modified": required(stored.updated_at, "updated_at"),
            "state": stored.status,
            "stateReason": stored.status_reason or None,
            "limitBytes": stored.limit_bytes,
            "sizeBytes": stored.size_bytes,
            "percentUsed": stored.percent_used,
            "isFull": stored.is_full,
            "measuredAt": stored.measured_at,
            "lastUsedAt": stored.last_used_at,
            "deletesOn": stored.deletes_on,
            **self.status_fields(stored),
        }
        return self.manifest_dict(metadata, spec, status)

    def cache_invalidations(self) -> None:
        """Invalidate the cached resource, and the user's cached lists of resources of this kind."""
        if self.stored:
            self.model.get_cached_object(pk=self.stored.pk, invalidate=True)
        if self.user_profile:
            self.model.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    # -------------------------------------------------------------------------
    # CLI commands
    # -------------------------------------------------------------------------
    def example_status(self) -> SmarterDictType:
        """
        Return placeholder status values for the example manifest.

        :returns: The required status fields that both kinds share.
        """
        now = timezone.now()
        return {
            "accountNumber": "3141-5926-5359",
            "username": "larry",
            "recordLocator": "abc123def456",
            "created": now,
            "modified": now,
            "state": StoredData.StatusChoices.READY.value,
            "limitBytes": 500 * 1024 * 1024,
        }

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest.

        The example describes the storage of a clinic's appointment booking app, whose data is deleted after 180 days
        without use.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The manifest, with placeholder status values.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        name = f"example_{self.model._meta.db_table.removeprefix('storage_')}"
        metadata = self.metadata_class(
            name=name,
            description=f"The {self.model._meta.verbose_name} of an app that books a clinic's appointments.",
            version="1.0.0",
            tags=["example"],
            annotations={"smarter.sh/storage/purpose": "example"},
        )
        spec = {"config": {"limitMb": 500, "lifecycle": {"deleteAfterDaysUnused": 180}}}
        data = self.manifest_dict(metadata, spec, self.example_status())
        return self.json_response_ok(command=command, data=data)

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the resources that the user has permission to read, optionally filtered by name.

        At most :data:`MAX_RESULTS` resources are returned.

        :param request: The request.
        :param args: Not used.
        :param kwargs: The command's parameters: optionally a ``name``, and a selector of annotations.
        :returns: The resources, in order of name, and the titles of their columns.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )
        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")
        rows = self.model.objects.with_read_permission_for(self.user_profile.user)
        if name:
            rows = rows.filter(name=name)
        rows = self.filter_by_annotation_selector(rows, kwargs)
        items = []
        for row in rows.order_by("name")[:MAX_RESULTS]:
            item = self.to_camel_case(self.SerializerClass(row).data)
            items.append(item)
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=self.SerializerClass()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def check_request(self, stored: Optional[StoredT], command: SmarterJournalCliCommands) -> None:
        """
        Validate the manifest's size limit and deletion date.

        The limit must not exceed the platform's maximum, and a new deletion date must be in the future.

        These checks are made here, rather than in the manifest's Pydantic model, so that an existing resource can still
        be described after the operator lowers the maximum limit, or after its deletion date has passed.

        :param stored: The existing resource, or None if it is about to be created.
        :param command: The command that is being processed.
        :raises SAMStoredDataBrokerError: If the limit exceeds the platform's maximum, or the manifest sets a new
            deletion date that is not in the future.
        """
        config = self.manifest.spec.config
        largest = getattr(smarter_settings, self.largest_limit_setting)
        if config.limitMb is not None and config.limitMb > largest:
            raise SAMStoredDataBrokerError(
                f"limitMb is {config.limitMb}, but this platform allows at most {largest}.",
                thing=self.kind,
                command=command,
            )
        delete_on: Optional[datetime.date] = config.lifecycle.deleteOn
        is_new_date = stored is None or stored.delete_on != delete_on
        if delete_on is not None and is_new_date and delete_on <= timezone.now().date():
            raise SAMStoredDataBrokerError(
                f"lifecycle.deleteOn is {delete_on}, which has passed.", thing=self.kind, command=command
            )

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the resource from the manifest, and provision its storage.

        Applying a manifest counts as a use of the data, so it restarts the inactivity period of the resource's
        lifecycle, even if the manifest is unchanged.

        .. note::

            Tags are set separately from the other fields, because they are managed by a ``TaggableManager``.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker is not ready, or has no manifest.
        :raises SAMStoredDataBrokerError: If the manifest's limit or deletion date is not valid, or the resource cannot
            be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        self.check_request(self.stored, command)
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        with transaction.atomic():
            stored = self.stored
            if stored is None:
                stored = self.model(**data)
                changed_fields = list(data)
            else:
                changed_fields = self.assign_changed_fields(stored, data)
            if {"lifecycle", "unused_days", "delete_on"} & set(changed_fields):
                # any notices already sent refer to the previous deletion date, so notify the owner again.
                stored.notice_days = None
                stored.notified_on = None
            changed = bool(changed_fields) or self.tags_changed(stored, tags)
            try:
                # save only if something changed. See assign_changed_fields().
                if changed:
                    stored.save()
                    stored.tags.set(tags)
            except Exception as e:
                raise SAMStoredDataBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
            provide(stored)
            # applying the manifest counts as a use of the data, which restarts its inactivity period.
            queue_record_storage_use(str(self.kind), stored.pk)
            if "limit_mb" in changed_fields:
                # measure now, rather than at the next hourly run, so that raising the limit of a full database
                # reopens it immediately.
                queue_measure_storage()
        self._stored = stored
        if changed:
            self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the resource as a manifest, including its status.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If there is no resource with this name that the user has permission to read.
        :raises SAMStoredDataBrokerError: If the resource cannot be converted to a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._stored = self.readable_by_name(self.model, self.stored)  # type: ignore[assignment]
        if not self._stored:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMStoredDataBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @memoized_dependencies
    def dependencies(self) -> list[SAMDependency]:
        """
        Return the brokers of the resources that depend on this one.

        :returns: A broker for each of :meth:`dependents`.
        """
        return self.dependency_brokers_for(self.stored)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the resource and its data.

        The data is deleted asynchronously, and a final backup is retained for 30 days.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: An empty response.
        :raises SAMBrokerNotFoundError: If the resource does not exist.
        :raises SAMBrokerDependenciesError: If other resources depend on it.
        :raises SAMStoredDataBrokerError: If the resource cannot be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.stored:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            self.stored.delete()
            self._stored = None
        except Exception as e:
            raise SAMStoredDataBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def refuse(self, command_name: str) -> SmarterJournaledJsonResponse:
        """
        Reject a command that is not applicable to stored data.

        :param command_name: The name of the command.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(command_name)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} {command_name}() is not implemented.", thing=self.kind, command=command
        )

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Reject the ``prompt`` command, because stored data cannot be prompted.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        return self.refuse(self.prompt.__name__)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Reject the ``deploy`` command, because applying the manifest already provisions the storage.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        return self.refuse(self.deploy.__name__)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Reject the ``undeploy`` command.

        Stored data is retained until its lifecycle ends or the resource is deleted.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        return self.refuse(self.undeploy.__name__)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an empty ``logs`` response, because stored data has no logs.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The response.
        """
        return self.json_response_logs()


__all__ = ["SAMStoredDataBroker", "SAMStoredDataBrokerError"]
