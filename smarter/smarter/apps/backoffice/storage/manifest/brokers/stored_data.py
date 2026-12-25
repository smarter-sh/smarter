# pylint: disable=W0718
"""What the brokers of the Database and FileStore manifests share (ADR-054)."""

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

StoredT = TypeVar("StoredT", Database, FileStore)
"""The model of the broker's kind."""


class SAMStoredDataBrokerError(SAMBrokerError):
    """Base exception for the brokers of the Database and FileStore manifests."""

    @property
    def get_formatted_err_message(self):
        """The heading of this error's message."""
        return f"Smarter API {self.thing} Manifest Broker Error"


def lifecycle_fields(lifecycle: SAMStorageLifecycle) -> SmarterDictType:
    """
    Return the ORM fields of a manifest's lifecycle.

    :param lifecycle: The manifest's ``spec.config.lifecycle``.
    :returns: The fields.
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
    Return the manifest's lifecycle of a Database or a FileStore.

    :param stored: The resource.
    :returns: The lifecycle.
    """
    keep_forever = True if stored.lifecycle == StoredData.LifecycleChoices.FOREVER else None
    return SAMStorageLifecycle(
        deleteAfterDaysUnused=stored.unused_days, deleteOn=stored.delete_on, keepForever=keep_forever
    )


class SAMStoredDataBroker(AbstractBroker[StoredT, StoredT], Generic[StoredT]):
    """
    The ``smarter`` CLI commands of a kind of stored data: ``apply``, ``describe``, ``get`` and ``delete``.

    Applying a manifest saves its resource, and a worker creates what it needs. ``deploy`` and ``undeploy`` don't apply
    to stored data.
    """

    model: ClassVar[Any]
    """The Django ORM model of the kind."""

    metadata_class: ClassVar[type[AbstractSAMMetadataBase]]
    """The Pydantic model of the manifest's metadata."""

    largest_limit_setting: ClassVar[str]
    """The setting with the largest limit that a manifest may ask for."""

    _manifest: Optional[AbstractSAMBase] = None
    _stored: Optional[StoredT] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug("broker for %s %s is %s.", self.kind, self.name, self.ready_state)

    # -------------------------------------------------------------------------
    # what each kind does its own way
    # -------------------------------------------------------------------------
    def manifest_dict(
        self, metadata: AbstractSAMMetadataBase, spec: SmarterDictType, status: Optional[SmarterDictType]
    ) -> SmarterDictType:
        """
        Return a manifest of the kind.

        :param metadata: Its metadata.
        :param spec: Its spec.
        :param status: The fields of its status that both kinds have.
        :returns: The manifest, as JSON's types.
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
        Return the fields of the kind's status that the other kind doesn't have.

        :param stored: The resource.
        :returns: The fields.
        """
        return {}

    # -------------------------------------------------------------------------
    # the broker's properties
    # -------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        """A broker is ready if it has a manifest, or an account."""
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
        """The user's resource with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._stored:
            return self._stored
        if not self.user_profile or not self.name:
            return None
        self._stored = self.model.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._stored

    @property
    def formatted_class_name(self) -> str:
        """The class name, for logging."""
        return self.formatted_text(f"{type(self).__name__}[{id(self)}]")

    @property
    def manifest(self) -> Any:
        """The manifest, as a Pydantic model, from the client's manifest data."""
        if self._manifest is None and self.manifest_data is not None:
            self._manifest = self._pydantic_model.model_validate(self.manifest_sections)
        return self._manifest

    @property
    def ORMModelClass(self) -> Any:
        """The Django model of the kind."""
        return self.model

    # -------------------------------------------------------------------------
    # from the manifest to the ORM, and back
    # -------------------------------------------------------------------------
    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into a dict of the model's fields.

        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        config = self.manifest.spec.config
        retval = {**super().manifest_to_django_orm()}
        # its own columns hold what the spec's config says.
        retval.pop("config", None)
        retval["limit_mb"] = config.limitMb
        retval.update(lifecycle_fields(config.lifecycle))
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """Convert the resource into a manifest dict, with its status."""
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
        """Invalidate the cached resource, and the user's cached lists."""
        if self.stored:
            self.model.get_cached_object(pk=self.stored.pk, invalidate=True)
        if self.user_profile:
            self.model.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    # -------------------------------------------------------------------------
    # the commands
    # -------------------------------------------------------------------------
    def example_status(self) -> SmarterDictType:
        """
        Return the example manifest's status, whose values are made up.

        :returns: The fields that both kinds have.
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
        """Return an example manifest of a clinic's app, whose data is deleted after six months without use."""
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
        """Return the resources that the user may read, optionally filtered by name."""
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
        Check what a manifest asks for against the platform's limits, and the calendar.

        It is checked here, not by the manifest's model, so that a resource can still be described after the operator
        lowers the largest limit, or its date has passed.

        :param stored: The resource as it is, or None for a new one.
        :param command: The command.
        :raises SAMStoredDataBrokerError: If it asks for too much, or for a date that has passed.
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
        Create or update the resource from the manifest, and have what it needs created.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.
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
                # the notices that the owner had were about the old date.
                stored.notice_days = None
                stored.notified_on = None
            changed = bool(changed_fields) or self.tags_changed(stored, tags)
            try:
                # an unchanged resource is not saved again: see assign_changed_fields().
                if changed:
                    stored.save()
                    stored.tags.set(tags)
            except Exception as e:
                raise SAMStoredDataBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
            provide(stored)
            # applying the manifest counts as using the data, which postpones its deletion.
            queue_record_storage_use(str(self.kind), stored.pk)
            if "limit_mb" in changed_fields:
                # a larger limit opens a full database again at once, rather than within the hour.
                queue_measure_storage()
        self._stored = stored
        if changed:
            self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Return the resource as a manifest, with its status."""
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
        """Return brokers for the resources that use this one.

        :return: A broker for each of :meth:`dependents`.
        :rtype: list[SAMDependency]
        """
        return self.dependency_brokers_for(self.stored)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Delete the resource and its data, of which a final backup is kept for a month.

        Refused while other resources use it.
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
        Refuse a command that doesn't apply to stored data.

        :param command_name: The command.
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(command_name)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} {command_name}() is not implemented.", thing=self.kind, command=command
        )

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Refuse the ``prompt`` command: stored data cannot be prompted."""
        return self.refuse(self.prompt.__name__)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: applying the manifest creates the storage.

        :raises SAMBrokerNotImplementedError: always.
        """
        return self.refuse(self.deploy.__name__)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Refuse the ``undeploy`` command: stored data is kept until its lifecycle ends, or it is deleted."""
        return self.refuse(self.undeploy.__name__)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Return a ``logs`` response whose logs are empty: stored data has none."""
        return self.json_response_logs()


__all__ = ["SAMStoredDataBroker", "SAMStoredDataBrokerError"]
