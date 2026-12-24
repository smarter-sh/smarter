# pylint: disable=W0718,R0904
"""
Smarter API Vectorstore Manifest handler.

The broker converts between Vectorstore manifests and the
:class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreMeta` model, and implements the ``smarter``
CLI commands for Vectorstores:

- ``apply``: create or update the Vectorstore. It does not create the database.
- ``deploy``: create the database: a self-hosted Qdrant server, or a managed index. It returns at
  once, provisioning, and a Celery task creates the database. Follow it with ``describe``, whose
  status has the deploy's conditions, attempts and last error.
- ``undeploy``: stop serving. A self-hosted server's data is kept.
- ``delete``: destroy the database and all of its data, unless deletionProtection is enabled,
  then delete the Vectorstore.
- ``documents``: list its documents, add documents to it (files, text or a url), or remove one.
- ``describe``, ``get``, ``logs`` and ``example_manifest``.

Account admins, i.e. staff, may apply, deploy, undeploy and delete their own Vectorstores.
Anyone may describe and get the Vectorstores that are shared with them.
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


def count_documents(count: int) -> str:
    """
    A number of documents, for a person: no documents, 1 document, 2 documents.

    :param count: The number.
    :returns: The number, with the word.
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


class SAMVectorstoreBrokerError(SAMBrokerError):
    """Base exception for Smarter API Vectorstore Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The error's title."""
        return "Smarter API Vectorstore Manifest Broker Error"


class SAMVectorstoreBroker(AbstractBroker[VectorstoreMeta, VectorstoreMeta]):
    """Broker for Vectorstore manifests.

    See the module's documentation.
    """

    _manifest: Optional[SAMVectorstore] = None
    _pydantic_model: Type[SAMVectorstore] = SAMVectorstore
    deployable = True
    _vectorstore: Optional[VectorstoreMeta] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The serializer of a vectorstore."""
        return VectorstoreSerializer

    @property
    def ready(self) -> bool:
        """A broker is ready if it has a manifest, or an account."""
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
        """The user's own Vectorstore with the broker's name, else one shared with them.

        It is never created here.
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
        """The Vectorstore, if the user is a superuser."""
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
        Spec.embeddings.provider, the nearest: the user's own Provider, else their account's, else that of the nearest.

        account that shares with theirs, ending with the built-in ones. See
        :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.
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
        Spec.connection, the nearest: the user's own ApiConnection, else their account's, else that of the nearest.

        account that shares with theirs. See :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.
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
        """The VectorstoreMeta fields of the manifest."""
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
        """The Vectorstore's spec, as it was applied."""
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
        """The Vectorstore as a manifest, with its status."""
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
        """Returns a formatted string of the class name for logging purposes."""
        return self.formatted_text(f"{SAMVectorstoreBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The manifest kind, ``Vectorstore``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMVectorstore]:
        """The Vectorstore manifest, as a Pydantic model, from the client's manifest data."""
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
        """The Django model of a vectorstore."""
        return VectorstoreMeta

    @property
    def orm_meta_instance(self) -> Optional[VectorstoreMeta]:  # type: ignore[override]
        """The vectorstore, or None if it does not exist."""
        return self.vectorstore

    @property
    def orm_instance(self) -> Optional[VectorstoreMeta]:  # type: ignore[override]
        """The vectorstore, or None if it does not exist."""
        return self.vectorstore

    def cache_invalidations(self) -> None:
        """Invalidate the owner's cached vectorstores, and the cached vectorstore."""
        if self.user_profile:
            invalidate_all_cached_vectorstores_for_user_profile(self.user_profile)
        if self._vectorstore:
            VectorstoreMeta.get_cached_object(pk=self._vectorstore.pk, invalidate=True)
        return super().cache_invalidations()

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """An example Vectorstore manifest: a self-hosted Qdrant database for a knowledge base."""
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
        """The Vectorstores that the user may read, optionally filtered by name."""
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
        Create or update the Vectorstore.

        It does not create its database: deploy does.

        Once it is deployed, its backend, hosting, index, and self-hosted storage cannot change,
        because the database would no longer match. If its embeddings model changes, its loaded
        documents are loaded again.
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
        Copy the manifest's fields, and its resolved relations, onto the Vectorstore.

        Its index name is set only when it has none, or while it is pending.

        :param vectorstore: The Vectorstore, new or existing. Changed in place, not saved.
        :param data: The manifest's fields, from :meth:`manifest_to_django_orm`, without the tags and the read-only ones.
        :param provider: The resolved embeddings Provider.
        :param connection: The resolved ApiConnection, or None.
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
        Check that the manifest changes none of a deployed Vectorstore's fixed fields.

        :param existing: The Vectorstore, which is deployed, or being deployed.
        :param spec: The manifest's spec.
        :param command: The journal command, for errors.
        :returns: True if its embeddings provider, model or chunk size changes, so that its
            loaded documents must be loaded again.
        :raises SAMVectorstoreBrokerError: If the manifest changes a field of ``IMMUTABLE_WHILE_DEPLOYED``.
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
        )
        new_embeddings = (
            spec.embeddings.provider,
            spec.embeddings.model,
            spec.embeddings.chunkSize,
        )
        reload_documents = previous_embeddings != new_embeddings
        return reload_documents

    @staticmethod
    def reload_documents(vectorstore: VectorstoreMeta) -> int:
        """
        Load the loaded documents again, e.g. with a new embeddings model.

        Each is pending again, and queued at once if the vectorstore is ready, or else once its deploy is over.
        """
        documents = list(vectorstore.documents.filter(status=VectorstoreDocumentStatus.LOADED))  # type: ignore[attr-defined]
        for document in documents:
            document.status = VectorstoreDocumentStatus.PENDING
            document.save(update_fields=["status", "updated_at"])
            queue.queue_load_vectorstore_document(document)
        return len(documents)

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Not implemented: a Vectorstore cannot be prompted.

        :param request: The request.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """The Vectorstore as a manifest, with its status."""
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
        """Return the Vectorsearches that search a Vectorstore.

        :param instance: The VectorstoreMeta.
        :type instance: VectorstoreMeta
        :return: The Vectorsearches whose ``spec.vectorstore`` is the Vectorstore.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        return [(SAMKinds.VECTORSEARCH.value, Vectorsearch.objects.filter(vectorstore=instance))]

    @classmethod
    def references(cls, instance: VectorstoreMeta) -> SAMDependents:
        """Return the resources that a Vectorstore uses: its ApiConnection, its embeddings Provider, and the Secret of its api key.

        :param instance: The Vectorstore's VectorstoreMeta.
        :type instance: VectorstoreMeta
        :return: Its ApiConnection, Provider and Secret, of those that it has.
        :rtype: SAMDependents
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
        """Return brokers for the Vectorsearches that search this Vectorstore.

        :return: A broker for each Vectorsearch whose ``spec.vectorstore`` is this Vectorstore.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.vectorstore)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Vectorstore, unless deletionProtection is enabled, and its database and data.

        One that was never deployed is deleted now. A deployed one is deleting until the infrastructure
        worker has destroyed its database (``delete_vectorstore``), and then it is deleted.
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
        """Create the database, in a Celery task, and return at once, provisioning.

        A Pinecone index takes a minute or two to initialize, and a self-hosted server several, so the
        task creates the database, and checks it until it is ready: follow it with describe, whose
        status has the deploy's conditions, attempts and last error. What can be checked at once is
        an error now: an inactive Vectorstore, or an api key that the database refuses.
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
        """Queue stopping serving, which the infrastructure worker does (``undeploy_vectorstore``).

        A self-hosted server's data is kept, and a managed index is left as it is.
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
        List the Vectorstore's documents, add documents to it, or remove one, as the cli's ``documents`` command does.

        - Without files, text or a url, and without ``remove``, it lists them, for anyone who may read the Vectorstore.
        - With files (multipart/form-data ``files``), ``text`` or ``url``, it adds them, with optional
          ``metadata``, as :mod:`smarter.apps.backoffice.vectorstore.sources` reads them. They are loaded in the background,
          once the Vectorstore is ready.
        - With the query parameter ``remove``, a document's id or name, it removes that document, in the background.

        Adding and removing require an account admin who owns the Vectorstore. A request that it can't
        carry out, e.g. a file without text, or a name that no document has, is an error with its reason.

        :param request: The request.
        :returns: The Vectorstore's documents after the command, and what it changed, as
            :class:`~smarter.apps.backoffice.api.v1.contract.models.CliApiDocuments`.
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
        Say what the ``documents`` command did.

        :param name: The Vectorstore's name.
        :param count: The number of its documents.
        :param added: What was added, if anything.
        :param removed: The document being removed, if any.
        :returns: A sentence or two.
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
        """A self-hosted Qdrant server's recent logs."""
        command = SmarterJournalCliCommands(self.logs.__name__)
        vectorstore = self.owned_vectorstore(command)
        logs = VectorstoreService(vectorstore).backend.logs() if vectorstore.is_self_hosted else None
        return self.json_response_logs(logs or "")


__all__ = ["SAMVectorstoreBroker", "SAMVectorstoreBrokerError"]
