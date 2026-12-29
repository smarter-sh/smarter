# pylint: disable=W0718,R0904
"""
The broker of Vectorstore manifests, which implements the ``smarter`` CLI's commands for them.

:class:`SAMVectorstoreBroker` converts between Vectorstore manifests and the
:class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreMeta` model, and carries out these commands:

- ``apply``: create or update the Vectorstore. It does not create the database.
- ``deploy``: create the database, a self-hosted Qdrant server or a managed index. It returns at once, and a Celery task
  creates the database. Follow it with ``describe``, whose status has the deploy's conditions, attempts and last error.
- ``undeploy``: stop serving. A self-hosted server's data is kept.
- ``delete``: destroy the database and all of its data, unless ``deletionProtection`` is enabled, then delete the
  Vectorstore.
- ``documents``: list the documents, add documents (files, text or a url), or remove one.
- ``logs``: return a self-hosted server's recent logs.
- ``describe``, ``get`` and ``example_manifest``.

Only a superuser may apply, deploy, undeploy or delete a Vectorstore, add or remove its documents, or read its logs. Any
user may describe and get the Vectorstores that they own or that are shared with them, and list their documents.
"""

import datetime
from collections.abc import Mapping
from typing import List, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from django.utils.datastructures import MultiValueDict
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.api.v1.contract.models import CliApiDocuments
from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.llmtool.plugin.safe_http import SafeHttpError
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.vectorstore.caching import (
    invalidate_all_cached_vectorstores_for_user_profile,
)
from smarter.apps.backoffice.vectorstore.contract.models import VectorstoreApiDocument
from smarter.apps.backoffice.vectorstore.deployment import VectorstoreDeploymentState
from smarter.apps.backoffice.vectorstore.extract import VectorstoreExtractionError
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.metadata import (
    SAMVectorstoreMetadata,
)
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.model import (
    SAMVectorstore,
)
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.spec import (
    SAMVectorstoreEmbeddings,
    SAMVectorstoreIndex,
    SAMVectorstoreMaintenance,
    SAMVectorstoreSelfHosted,
    SAMVectorstoreSpec,
)
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.status import (
    SAMVectorstoreStatus,
)
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreDocumentStatus,
    VectorstoreMeta,
    VectorstoreStatus,
)
from smarter.apps.backoffice.vectorstore.serializers import VectorstoreSerializer
from smarter.apps.backoffice.vectorstore.service import (
    DocumentsAdded,
    VectorstoreService,
    VectorstoreServiceError,
)
from smarter.apps.backoffice.vectorstore.sources import (
    request_files,
    request_metadata,
    request_sources,
)
from smarter.apps.backoffice.vectorstore.tasks import queue
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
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

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.VECTORSTORE_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The maximum number of resources that :meth:`SAMVectorstoreBroker.get` returns."""


def count_documents(count: int) -> str:
    """
    Return a number of documents in words, for a message: no documents, 1 document, 2 documents.

    :param count: The number.
    :returns: The number, with the noun.
    """
    if count == 0:
        return "no documents"
    if count == 1:
        return "1 document"
    return f"{count} documents"


IMMUTABLE_WHILE_DEPLOYED = {
    # what cannot change once the database exists, because it would no longer match it.
    "backend": lambda spec: spec.backend,
    "hosting": lambda spec: spec.hosting,
    "index.name": lambda spec: spec.index.name,
    "index.dimension": lambda spec: spec.index.dimension,
    "index.metric": lambda spec: spec.index.metric,
    "selfHosted.storage": lambda spec: spec.selfHosted.storage if spec.selfHosted else None,
    "pinecone": lambda spec: spec.pinecone.model_dump() if spec.pinecone else None,
}
"""
The manifest's fields that can't change once the Vectorstore's database exists, because it would no longer match them.

Each value is a function that returns the field from a spec, so that the current and the new spec can be compared.
"""


class SAMVectorstoreBrokerError(SAMBrokerError):
    """A command of the Vectorstore broker failed."""

    @property
    def get_formatted_err_message(self):
        """The title of the error in the command's response."""
        return "Smarter API Vectorstore Manifest Broker Error"


class SAMVectorstoreBroker(AbstractBroker[VectorstoreMeta, VectorstoreMeta]):
    """
    The broker of Vectorstore manifests.

    See the module's description for its commands.

    It is ready once it has a manifest or an account. Its database work is queued with
    :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`, so that no command waits for a database to be created or
    destroyed.
    """

    _manifest: Optional[SAMVectorstore] = None
    _pydantic_model: Type[SAMVectorstore] = SAMVectorstore
    deployable = True
    _vectorstore: Optional[VectorstoreMeta] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The serializer of the Vectorstores that ``get`` returns."""
        return VectorstoreSerializer

    @property
    def ready(self) -> bool:
        """
        Whether the broker can process a command: it has a manifest, or an account.

        It sends the ``broker_ready`` signal the first time that it is.
        """
        if self._ready:
            return self._ready
        if not super().ready:
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def vectorstore(self) -> Optional[VectorstoreMeta]:
        """
        The Vectorstore with the broker's name: the user's own, or else the last updated one that they may read.

        It is None if there is no such Vectorstore, or the broker has no user or name. It is never created here.
        """
        if self._vectorstore:
            return self._vectorstore
        if not self.user_profile or not self.name:
            return None
        self._vectorstore = (
            VectorstoreMeta.objects.filter(user_profile=self.user_profile, name=self.name).first()
            or VectorstoreMeta.objects.filter(name=self.name)
            .with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
            .order_by("-updated_at")
            .first()
        )
        return self._vectorstore

    def owned_vectorstore(self, command: SmarterJournalCliCommands) -> VectorstoreMeta:
        """
        Return the Vectorstore for a command that changes it, or reads its logs, which only a superuser may run.

        :param command: The command, for the errors.
        :returns: The Vectorstore.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If there is no Vectorstore with the broker's name.
        """
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind, command=command)
        self.constrain_to_superuser(command)
        vectorstore = self.vectorstore
        if vectorstore is None or (
            vectorstore.user_profile_id != self.user_profile.pk  # type: ignore[attr-defined]
            and not self.user_profile.user.is_superuser
        ):
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        return vectorstore

    # -------------------------------------------------------------------------
    # resolving names
    # -------------------------------------------------------------------------
    def resolve_provider(self, name: str) -> Provider:
        """
        Return the Provider that the manifest's ``spec.embeddings.provider`` names.

        If several have the name, the nearest is chosen: the user's own, else their account's, else that of the nearest
        account that shares with theirs, ending with the built-in ones. See
        :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.

        :param name: The Provider's name.
        :returns: The Provider.
        :raises SAMBrokerNotFoundError: If the user can read no Provider with that name.
        """
        assert self.user_profile is not None
        provider: Optional[Provider] = resolve_by_name_or_none(
            Provider.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        if provider is None:
            raise SAMBrokerNotFoundError(
                f"spec.embeddings.provider: Provider {name} not found, or not shared with you.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return provider

    def resolve_connection(self, name: Optional[str]) -> Optional[ApiConnection]:
        """
        Return the ApiConnection that the manifest's ``spec.connection`` names.

        If several have the name, the nearest is chosen, as :meth:`resolve_provider` does.

        :param name: The ApiConnection's name, or None for a self-hosted database.
        :returns: The ApiConnection, or None if there is no name.
        :raises SAMBrokerNotFoundError: If the user can read no ApiConnection with that name.
        """
        if not name:
            return None
        assert self.user_profile is not None
        connection: Optional[ApiConnection] = resolve_by_name_or_none(
            ApiConnection.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        if connection is None:
            raise SAMBrokerNotFoundError(
                f"spec.connection: ApiConnection {name} not found, or not shared with you.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return connection

    # -------------------------------------------------------------------------
    # conversions
    # -------------------------------------------------------------------------
    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to the fields of a VectorstoreMeta.

        The spec is stored as a whole, without ``sharing``, which is a field of its own, and the settings that are
        queried or displayed are also columns.

        :returns: The fields. The embeddings Provider and the ApiConnection, which :meth:`apply` resolves, are not among
            them.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        spec = self.manifest.spec
        retval = {**super().manifest_to_django_orm()}
        retval.update(
            {
                # sharing is a field of its own.
                "spec": spec.model_dump(mode="json", exclude={"sharing"}),
                "backend": spec.backend,
                "hosting": spec.hosting,
                "is_active": spec.isActive,
                "dimension": spec.index.dimension,
                "metric": spec.index.metric,
                "deletion_protection": spec.index.deletionProtection,
                "embeddings_model": spec.embeddings.model,
            }
        )
        return retval

    def spec_of(self, vectorstore: VectorstoreMeta) -> SAMVectorstoreSpec:
        """
        Return the ``spec`` of a Vectorstore's manifest, as it was applied.

        A Vectorstore without a stored spec, e.g. one that was not created by a manifest, gets one from its columns.

        :param vectorstore: The Vectorstore.
        :returns: The spec, with the Vectorstore's current ``sharing``.
        """
        data = dict(vectorstore.spec or {})
        if not data:
            data = {
                "backend": vectorstore.backend,
                "hosting": vectorstore.hosting,
                "connection": vectorstore.connection.name if vectorstore.connection else None,
                "index": {"dimension": vectorstore.dimension, "metric": vectorstore.metric},
                "embeddings": {
                    "provider": vectorstore.embeddings_provider.name if vectorstore.embeddings_provider else "",
                    "model": vectorstore.embeddings_model,
                },
            }
        data["sharing"] = vectorstore.sharing
        return SAMVectorstoreSpec(**data)

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the Vectorstore to a manifest, with its status.

        :returns: The manifest, as JSON, or None if there is no Vectorstore.
        """
        vectorstore = self.vectorstore
        if not vectorstore:
            return None
        meta = SAMVectorstoreMetadata(
            name=vectorstore.name,
            description=vectorstore.description,
            version=vectorstore.version,
            tags=vectorstore.tags_list,
            annotations=vectorstore.annotations,
        )
        deployment = VectorstoreDeploymentState.of(vectorstore)
        status = SAMVectorstoreStatus(
            accountNumber=required(
                vectorstore.user_profile.account.account_number, "vectorstore.user_profile.account.account_number"
            ),
            username=vectorstore.user_profile.user.username,
            recordLocator=vectorstore.record_locator,
            created=required(vectorstore.created_at, "vectorstore.created_at"),
            modified=required(vectorstore.updated_at, "vectorstore.updated_at"),
            vectorstoreStatus=vectorstore.status,
            message=vectorstore.status_message or None,
            indexName=vectorstore.index_name or None,
            endpoint=vectorstore.endpoint_url or None,
            apiKeySecret=vectorstore.api_key_secret.name if vectorstore.api_key_secret else None,
            vectorCount=vectorstore.vector_count,
            documentCount=vectorstore.documents.count(),  # type: ignore[attr-defined]
            snapshotCount=vectorstore.snapshots.count(),  # type: ignore[attr-defined]
            deployedAt=vectorstore.deployed_at,
            lastCheckedAt=vectorstore.last_checked_at,
            lastSnapshotAt=vectorstore.last_snapshot_at,
            lastMaintenanceAt=vectorstore.last_maintenance_at,
            conditions=deployment.conditions,
            attempt=deployment.attempt if deployment.id else None,
            maxAttempts=deployment.maxAttempts if deployment.id else None,
            nextRetryAt=deployment.nextRetryAt,
            lastError=deployment.lastError,
        )
        model = SAMVectorstore(
            apiVersion=self.api_version, kind=self.kind, metadata=meta, spec=self.spec_of(vectorstore), status=status
        )
        return model.model_dump(mode="json")

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """The class's name and the instance's id, formatted for log messages."""
        return self.formatted_text(f"{SAMVectorstoreBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The manifest's ``kind``: ``Vectorstore``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMVectorstore]:
        """
        The manifest that the client sent, validated as a :class:`SAMVectorstore`, or None if it sent none.

        :raises SAMVectorstoreBrokerError: If the manifest that was already loaded is of another class.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMVectorstore):
                raise SAMVectorstoreBrokerError("Cached manifest is not a SAMVectorstore instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMVectorstore.model_validate(self.manifest_sections)
        return self._manifest

    ORMMetaModelClass = VectorstoreMeta
    """The Django ORM model that holds the resource's name and owner: :class:`VectorstoreMeta`."""

    @property
    def ORMModelClass(self) -> Type[VectorstoreMeta]:
        """The Django model of a Vectorstore, :class:`VectorstoreMeta`."""
        return VectorstoreMeta

    @property
    def orm_meta_instance(self) -> Optional[VectorstoreMeta]:  # type: ignore[override]
        """The row that holds the resource's name and owner: the Vectorstore, or None if it does not exist."""
        return self.vectorstore

    @property
    def orm_instance(self) -> Optional[VectorstoreMeta]:  # type: ignore[override]
        """The row that holds the resource's settings: the Vectorstore, or None if it does not exist."""
        return self.vectorstore

    def cache_invalidations(self) -> None:
        """
        Invalidate the cached vectorstore, and the user's cached querysets of vectorstores.

        The base class's method then sends the signal that invalidates the other caches of the resource.
        """
        if self.user_profile:
            invalidate_all_cached_vectorstores_for_user_profile(self.user_profile)
        if self._vectorstore:
            VectorstoreMeta.get_cached_object(pk=self._vectorstore.pk, invalidate=True)
        return super().cache_invalidations()

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest: a self-hosted Qdrant database for a knowledge base.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        model = SAMVectorstore(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=SAMVectorstoreMetadata(
                name="example_knowledge_base",
                description="A self-hosted Qdrant vector database of a company's product documentation.",
                version="1.0.0",
                tags=["example", "rag", "qdrant"],
                annotations={"smarter.sh/vectorstore/purpose": "example"},
            ),
            spec=SAMVectorstoreSpec(
                backend="qdrant",
                hosting="self_hosted",
                index=SAMVectorstoreIndex(dimension=1536, metric="cosine"),
                embeddings=SAMVectorstoreEmbeddings(provider="openai", model="text-embedding-3-small"),
                selfHosted=SAMVectorstoreSelfHosted(storage="10Gi"),
                maintenance=SAMVectorstoreMaintenance(snapshotIntervalHours=24, snapshotRetention=7),
            ),
            status=SAMVectorstoreStatus(
                accountNumber=required(
                    smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
                ),
                username=smarter_cached_objects.smarter_admin.username,
                recordLocator="vectorstoremeta-abc123",
                created=datetime.datetime.now(),
                modified=datetime.datetime.now(),
                vectorstoreStatus=VectorstoreStatus.PENDING.value,
            ),
        )
        return self.json_response_ok(command=command, data=model.model_dump(mode="json"))

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        List the Vectorstores that the user may read, optionally only those with a name.

        :param request: The request.
        :param args: Not used.
        :param kwargs: The command's parameters: ``name``, and an annotation selector.
        :returns: The Vectorstores, ordered by name, at most :data:`MAX_RESULTS`, with the titles of their columns.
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
        vectorstores = VectorstoreMeta.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            vectorstores = vectorstores.filter(name=name)
        vectorstores = self.filter_by_annotation_selector(vectorstores, kwargs)
        items = [
            self.to_camel_case(VectorstoreSerializer(vectorstore).data)
            for vectorstore in vectorstores.order_by("name")[:MAX_RESULTS]
        ]
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=VectorstoreSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(  # pylint: disable=too-many-locals
        self, request: HttpRequest, *args, **kwargs
    ) -> SmarterJournaledJsonResponse:
        """
        Create or update the Vectorstore from the manifest, without creating its database, which :meth:`deploy` does.

        Once the Vectorstore is deployed, the fields of :data:`IMMUTABLE_WHILE_DEPLOYED` can't change. If its embeddings
        Provider or model, or its chunk size or overlap, changes, its loaded documents are loaded again. A
        self-hosted server that is running, or being created, is updated by the infrastructure worker.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The command's result.
        :raises SAMBrokerNotReadyError: If the broker has no manifest or user profile.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If the manifest names a Provider or an ApiConnection that the user can't read.
        :raises SAMVectorstoreBrokerError: If the manifest changes a field that can't change, or the Vectorstore can't
            be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind, command=command)
        self.constrain_to_superuser(command)
        spec = self.manifest.spec
        provider = self.resolve_provider(spec.embeddings.provider)
        connection = self.resolve_connection(spec.connection)
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)

        existing = VectorstoreMeta.objects.filter(
            user_profile=self.user_profile, name=self.manifest.metadata.name
        ).first()
        reload_documents = False
        if existing and existing.status != VectorstoreStatus.PENDING:
            reload_documents = self._check_deployed_spec_change(existing, spec, command)

        with transaction.atomic():
            vectorstore = existing or VectorstoreMeta(user_profile=self.user_profile)
            self._assign_vectorstore_fields(vectorstore, data, provider, connection, spec)
            try:
                vectorstore.save()
                vectorstore.tags.set(tags)
            except Exception as e:
                raise SAMVectorstoreBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._vectorstore = vectorstore

        if (
            existing
            and existing.is_self_hosted
            and existing.status in (VectorstoreStatus.PROVISIONING, VectorstoreStatus.READY)
        ):
            # e.g. its cpu or memory changed: the infrastructure worker applies it.
            queue.queue_provision_vectorstore(VectorstoreService(vectorstore))
        if reload_documents:
            self.reload_documents(vectorstore)
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    @staticmethod
    def _assign_vectorstore_fields(
        vectorstore: VectorstoreMeta,
        data: SmarterDictType,
        provider: Provider,
        connection: Optional[ApiConnection],
        spec: SAMVectorstoreSpec,
    ) -> None:
        """
        Copy the manifest's fields, and the resources that it names, to the Vectorstore, without saving it.

        The index's name is set only if the Vectorstore has none, or is pending, and so has no database yet.

        :param vectorstore: The Vectorstore, new or existing.
        :param data: The fields, from :meth:`manifest_to_django_orm`, without the tags and the read-only ones.
        :param provider: The embeddings Provider.
        :param connection: The ApiConnection, or None for a self-hosted database.
        :param spec: The manifest's spec.
        """
        for key, value in data.items():
            setattr(vectorstore, key, value)
        vectorstore.embeddings_provider = provider
        vectorstore.connection = connection
        if not vectorstore.index_name or vectorstore.status == VectorstoreStatus.PENDING:
            vectorstore.index_name = spec.index.name or vectorstore.default_index_name()

    def _check_deployed_spec_change(
        self, existing: VectorstoreMeta, spec: SAMVectorstoreSpec, command: SmarterJournalCliCommands
    ) -> bool:
        """
        Check that the manifest changes no fixed field of a deployed Vectorstore.

        :param existing: The Vectorstore, whose status is not pending.
        :param spec: The manifest's spec.
        :param command: The command, for the error.
        :returns: True if the embeddings Provider or model, or the chunk size or overlap, changes, so that the
            loaded documents must be loaded again.
        :raises SAMVectorstoreBrokerError: If the manifest changes a field of :data:`IMMUTABLE_WHILE_DEPLOYED`.
        """
        previous = self.spec_of(existing)
        changed = [field for field, value in IMMUTABLE_WHILE_DEPLOYED.items() if value(previous) != value(spec)]
        if changed:
            raise SAMVectorstoreBrokerError(
                f"{self.kind} {existing.name} is deployed, so {', '.join(changed)} cannot change. "
                "Delete it, and apply it again, to change them.",
                thing=self.kind,
                command=command,
            )
        previous_embeddings = (
            previous.embeddings.provider,
            previous.embeddings.model,
            previous.embeddings.chunkSize,
            previous.embeddings.chunkOverlap,
        )
        new_embeddings = (
            spec.embeddings.provider,
            spec.embeddings.model,
            spec.embeddings.chunkSize,
            spec.embeddings.chunkOverlap,
        )
        reload_documents = previous_embeddings != new_embeddings
        return reload_documents

    @staticmethod
    def reload_documents(vectorstore: VectorstoreMeta) -> int:
        """
        Load a Vectorstore's loaded documents again, e.g. with a new embeddings model.

        Each becomes pending. It is queued at once if the Vectorstore is ready, or else once its deploy is over.

        :param vectorstore: The Vectorstore.
        :returns: The number of documents.
        """
        documents = list(vectorstore.documents.filter(status=VectorstoreDocumentStatus.LOADED))  # type: ignore[attr-defined]
        for document in documents:
            document.status = VectorstoreDocumentStatus.PENDING
            document.save(update_fields=["status", "updated_at"])
            queue.queue_load_vectorstore_document(document)
        return len(documents)

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Raise an error, because a Vectorstore can't be prompted.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Vectorstore as a manifest, with its status.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user can read no Vectorstore with that name.
        :raises SAMVectorstoreBrokerError: If the Vectorstore can't be converted to a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        if not self.vectorstore:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMVectorstoreBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: VectorstoreMeta) -> SAMDependents:
        """
        Return the Vectorsearches that search a Vectorstore.

        :param instance: The Vectorstore.
        :returns: The Vectorsearches whose ``spec.vectorstore`` is the Vectorstore, with their kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        return [(SAMKinds.VECTORSEARCH.value, Vectorsearch.objects.filter(vectorstore=instance))]

    @classmethod
    def references(cls, instance: VectorstoreMeta) -> SAMDependents:
        """
        Return the resources that a Vectorstore uses.

        :param instance: The Vectorstore.
        :returns: Its ApiConnection, its embeddings Provider, and the Secret of its generated api key, each with its
            kind. The queryset of one that it doesn't have is empty.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        # Django's foreign key columns, which type checkers don't see.
        connection_id = instance.connection_id  # type: ignore[attr-defined]
        embeddings_provider_id = instance.embeddings_provider_id  # type: ignore[attr-defined]
        api_key_secret_id = instance.api_key_secret_id  # type: ignore[attr-defined]
        return [
            (
                SAMKinds.API_CONNECTION.value,
                ApiConnection.objects.filter(pk=connection_id) if connection_id else ApiConnection.objects.none(),
            ),
            (
                SAMKinds.PROVIDER.value,
                (
                    Provider.objects.filter(pk=embeddings_provider_id)
                    if embeddings_provider_id
                    else Provider.objects.none()
                ),
            ),
            (
                SAMKinds.SECRET.value,
                Secret.objects.filter(pk=api_key_secret_id) if api_key_secret_id else Secret.objects.none(),
            ),
        ]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return the brokers of the Vectorsearches that search this Vectorstore, which prevent its deletion.

        :returns: One broker for each Vectorsearch.
        """
        return self.dependency_brokers_for(self.vectorstore)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Vectorstore, with its database and data.

        One that was never deployed is deleted now. A deployed one has the status ``deleting`` until the infrastructure
        worker has destroyed its database, with the ``delete_vectorstore`` task, and is then deleted.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: An empty result.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If there is no Vectorstore with that name.
        :raises SAMBrokerDependenciesError: If a Vectorsearch searches it.
        :raises SAMVectorstoreBrokerError: If ``deletionProtection`` is enabled, or the deletion fails.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        vectorstore = self.owned_vectorstore(command)
        self.verify_no_dependencies(command)
        service = VectorstoreService(vectorstore)
        try:
            queue.queue_delete_vectorstore(service)
        except Exception as e:
            raise SAMVectorstoreBrokerError(
                f"Failed to delete {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        self._vectorstore = None
        self.cache_invalidations()
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Start creating the Vectorstore's database, in a Celery task, and return at once.

        A Pinecone index takes a minute or two to initialize, and a self-hosted server several. The task creates the
        database, and checks it until it is ready. Follow it with :meth:`describe`, whose status has the deploy's
        conditions, attempts and last error. An inactive Vectorstore, or an api key that the database refuses, is an
        error now.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The Vectorstore's manifest, with the status ``provisioning``.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If there is no Vectorstore with that name.
        :raises SAMVectorstoreBrokerError: If the deploy can't start.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        vectorstore = self.owned_vectorstore(command)
        try:
            queue.queue_deploy_vectorstore(VectorstoreService(vectorstore))
        except Exception as e:
            raise SAMVectorstoreBrokerError(
                f"Failed to deploy {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.django_orm_to_manifest_dict() or {})

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Queue the task that stops serving the Vectorstore, ``undeploy_vectorstore``, and return at once.

        A self-hosted server is deleted, and its data kept. A managed index is left as it is.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The Vectorstore's manifest.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If there is no Vectorstore with that name.
        :raises SAMVectorstoreBrokerError: If the task can't be queued.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        vectorstore = self.owned_vectorstore(command)
        try:
            queue.queue_undeploy_vectorstore(VectorstoreService(vectorstore))
        except Exception as e:
            raise SAMVectorstoreBrokerError(
                f"Failed to undeploy {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.django_orm_to_manifest_dict() or {})

    def documents(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        List the Vectorstore's documents, add documents to it, or remove one.

        - A request without files, ``text``, ``url`` or ``remove`` lists them, for any user who may read the
          Vectorstore.
        - A request with files (multipart/form-data ``files``), ``text`` or ``url`` adds them, with optional
          ``metadata``, as :mod:`smarter.apps.backoffice.vectorstore.sources` reads them. They are loaded in the
          background, once the Vectorstore is ready.
        - The query parameter ``remove``, a document's id or name, removes that document, in the background.

        Only a superuser may add or remove documents.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The Vectorstore's documents after the command, and what it changed, as
            :class:`~smarter.apps.backoffice.api.v1.contract.models.CliApiDocuments`.
        :raises SAMBrokerNotFoundError: If the user can read no Vectorstore with that name.
        :raises SAMBrokerPermissionError: If a user who is not a superuser adds or removes documents.
        :raises SAMVectorstoreBrokerError: If the request both adds and removes, or can't be carried out, e.g. because a
            file has no text, or no document has the name.
        """
        command = SmarterJournalCliCommands(self.documents.__name__)
        files = getattr(request, "FILES", None) or MultiValueDict()
        # a DRF request's data, else a Django request's form.
        raw_data = getattr(request, "data", None)
        if raw_data is None:
            raw_data = request.POST
        data = raw_data if isinstance(raw_data, Mapping) else {}
        remove = request.GET.get("remove")
        adding = bool(request_files(files) or data.get("text") or data.get("url"))
        if remove and adding:
            raise SAMVectorstoreBrokerError(
                "Add documents, or remove one, but not both.", thing=self.kind, command=command
            )
        if remove or adding:
            vectorstore = self.owned_vectorstore(command)
        else:
            readable = self.vectorstore
            if readable is None:
                raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
            vectorstore = readable
        service = VectorstoreService(vectorstore)
        added: Optional[DocumentsAdded] = None
        removed = None
        try:
            if remove:
                removed = queue.queue_delete_vectorstore_document(service.find_document(remove))
            elif adding:
                added = service.add_documents(request_sources(files, data), metadata=request_metadata(data))
        except (VectorstoreServiceError, VectorstoreExtractionError, SafeHttpError, ValueError) as e:
            # the client's request, which it can correct: a 400, with the reason.
            raise SAMVectorstoreBrokerError(str(e), thing=self.kind, command=command) from None
        documents = vectorstore.documents.order_by("-created_at")  # type: ignore[attr-defined]
        result = CliApiDocuments(
            vectorstore=vectorstore.name,
            documents=[VectorstoreApiDocument.from_model(row) for row in documents],
            added=[VectorstoreApiDocument.from_model(row) for row in added.added] if added else [],
            duplicates=[VectorstoreApiDocument.from_model(row) for row in added.duplicates] if added else [],
            queued=added.queued if added else None,
            removed=VectorstoreApiDocument.from_model(removed) if removed else None,
        )
        message = self.documents_message(vectorstore.name, len(result.documents), added, removed)
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=result.model_dump(mode="json"), message=message)

    @staticmethod
    def documents_message(name: str, count: int, added: Optional[DocumentsAdded], removed) -> str:
        """
        Return the message that says what the ``documents`` command did.

        :param name: The Vectorstore's name.
        :param count: The number of its documents.
        :param added: The documents that were added, or None.
        :param removed: The document that is being removed, or None.
        :returns: One to three sentences.
        """
        if removed is not None:
            return f"Vectorstore {name} is removing {removed.name}."
        if added is None:
            return f"Vectorstore {name} has {count_documents(count)}."
        message = f"Added {count_documents(len(added.added))} to Vectorstore {name}."
        duplicates = len(added.duplicates)
        if duplicates:
            verb = "was" if duplicates == 1 else "were"
            message += f" {count_documents(duplicates)} {verb} already in it."
        if added.added and not added.queued:
            message += " They are loaded once it is deployed and ready."
        return message

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a self-hosted Qdrant server's recent logs.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The logs, empty for a managed database, or if they can't be read.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If there is no Vectorstore with that name.
        """
        command = SmarterJournalCliCommands(self.logs.__name__)
        vectorstore = self.owned_vectorstore(command)
        logs = VectorstoreService(vectorstore).backend.logs() if vectorstore.is_self_hosted else None
        return self.json_response_logs(logs or "")


__all__ = ["SAMVectorstoreBroker", "SAMVectorstoreBrokerError"]
