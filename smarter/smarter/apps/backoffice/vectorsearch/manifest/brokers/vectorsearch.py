# pylint: disable=W0718,C0302
"""
The broker of Vectorsearch manifests, which implements the ``smarter`` CLI's commands for them.

A Vectorsearch is a saved search of a Vectorstore. Its manifest names the Vectorstore, and optionally a Secret, which
the broker resolves to the resources of those names that the user may use.
"""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.forms.models import model_to_dict
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.metadata import (
    SAMVectorsearchMetadata,
)
from smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.model import (
    SAMVectorsearch,
)
from smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.spec import (
    SAMVectorsearchSpec,
    SAMVectorsearchSpecConfig,
)
from smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.status import (
    SAMVectorsearchStatus,
)
from smarter.apps.backoffice.vectorsearch.models import (
    Vectorsearch,
    VectorsearchSearchType,
)
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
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
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import resolve_secret
from smarter.common.utils.decorators import camel_case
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
    __name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The maximum number of Vectorsearches that :meth:`SAMVectorsearchBroker.get` returns."""


class SAMVectorsearchBrokerError(SAMBrokerError):
    """Base exception of the broker of Vectorsearch manifests."""

    @property
    def get_formatted_err_message(self):
        """The heading of this error's message."""
        return "Smarter API Vectorsearch Manifest Broker Error"


class VectorsearchSerializer(ModelSerializer):
    """Serializer of the ``get`` command's Vectorsearches, with every field of the model."""

    # pylint: disable=C0115
    class Meta:
        model = Vectorsearch
        fields = "__all__"


class SAMVectorsearchBroker(AbstractBroker[Vectorsearch, Vectorsearch]):
    """
    Broker of Vectorsearch manifests.

    It supports ``apply``, ``describe``, ``get`` and ``delete``. ``deploy``, ``undeploy`` and ``prompt`` are not
    applicable to a Vectorsearch, and raise an error.

    The manifest refers to a Vectorstore and a Secret by name, ``vectorstoreName`` and ``authSecretName``, which
    :meth:`resolve_vectorstore` and :meth:`resolve_auth_secret` resolve to the foreign keys of the
    :class:`~smarter.apps.backoffice.vectorsearch.models.Vectorsearch`.
    """

    _manifest: Optional[SAMVectorsearch] = None
    _pydantic_model: Type[SAMVectorsearch] = SAMVectorsearch
    _vectorsearch: Optional[Vectorsearch] = None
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
    def SerializerClass(self) -> Type[VectorsearchSerializer]:
        """
        The serializer class of the ``get`` command.

        :returns: :class:`VectorsearchSerializer`.
        """
        return VectorsearchSerializer

    @property
    def ready(self) -> bool:
        """
        Whether the broker can process commands.

        The abstract broker must be ready, and there must be a manifest or an account. The ``broker_ready`` signal is
        sent when the value first becomes true, and the value is then kept.

        :returns: True if the broker is ready.
        """
        if self._ready:
            return self._ready
        retval = super().ready
        if not retval:
            logger.debug("AbstractBroker is not ready for %s", self.kind)
            return False
        retval = self.manifest is not None or self.account is not None
        logger.debug(
            "manifest presence indicates ready=%s for %s",
            retval,
            self.kind,
        )
        if retval:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def vectorsearch(self) -> Optional[Vectorsearch]:
        """
        The user's own Vectorsearch with the broker's name, which is created from the manifest if there is none.

        It is read from the database once, and then kept. If it doesn't exist and the broker has a manifest, reading
        this property **creates** it, with its Vectorstore, Secret and tags.

        .. note::

            Creating a row belongs in :meth:`apply`, not in a property. This property should also give way to the parent
            class's ``orm_instance``.

        :returns: The Vectorsearch, or None if there is neither a row nor a manifest.
        :raises SAMVectorsearchBrokerError: If the manifest names a Vectorstore or a Secret that the user may not use.
        """
        if self._vectorsearch:
            return self._vectorsearch

        try:
            # read the database, not the cache: a broker writes this vectorsearch, so it must be current.
            # get_cached_object(invalidate=True) was current too, but it also emptied the cache that
            # every other reader of this vectorsearch uses, each time a broker was built.
            self._vectorsearch = (
                Vectorsearch.objects.prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
                .get(user_profile=self.user_profile, name=self.name)
            )
            logger.debug(
                "retrieved existing Vectorsearch instance %s owned by %s from database.",
                self._vectorsearch,
                self.user_profile,
            )
            return self._vectorsearch
        except Vectorsearch.DoesNotExist:
            self._vectorsearch = None

        logger.debug(
            "Vectorsearch instance not found for user_profile %s. Attempting to create a new instance.",
            self.user_profile,
        )
        if self.manifest:
            data = self.manifest_to_django_orm()
            data["user_profile"] = self.user_profile
            vectorstore_name = data.pop("vectorstore_name", None)
            auth_secret_name = data.pop("auth_secret_name", None)
            data["vectorstore"] = self.resolve_vectorstore(vectorstore_name)
            data["auth_secret"] = self.resolve_auth_secret(auth_secret_name)
            logger.debug("Creating new Vectorsearch with data: %s", data)
            tags = data.pop("tags", [])
            self._vectorsearch = Vectorsearch.objects.create(**data)
            if self._vectorsearch and tags:
                self._vectorsearch.tags.set(tags)
            self._created = True
            logger.warning(
                "lazily created new Vectorsearch instance %s owned by %s. This logic should be handled in apply().",
                self._vectorsearch,
                self.user_profile,
            )
        else:
            logger.warning(
                "%s not found for user_profile %s",
                self._vectorsearch,
                self.user_profile,
            )

        return self._vectorsearch

    def resolve_vectorstore(self, vectorstore_name: str) -> VectorstoreMeta:
        """
        Return the Vectorstore that a manifest names, the nearest to the user.

        It is the user's own, else their account's, else that of the nearest account that shares with theirs, ending
        with the platform's. See :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.

        :param vectorstore_name: The manifest's ``vectorstoreName``.
        :returns: The Vectorstore.
        :raises SAMVectorsearchBrokerError: If no Vectorstore of that name is shared with the user.
        """
        vectorstore: Optional[VectorstoreMeta] = None
        if self.user_profile:
            vectorstore = resolve_by_name_or_none(
                VectorstoreMeta.objects, vectorstore_name, self.user_profile  # type: ignore[arg-type]
            )
        if vectorstore is None:
            raise SAMVectorsearchBrokerError(
                f"VectorstoreMeta '{vectorstore_name}' not found, or not shared with {self.user_profile}.",
                thing=self.kind,
            )
        return vectorstore

    def resolve_auth_secret(self, auth_secret_name: Optional[str]) -> Optional[Secret]:
        """
        Return the Secret that a manifest names, if it names one.

        It is the user's own, else one of their account's that they may manage, never another account's. See
        :func:`smarter.apps.core.secret.utils.resolve_secret`.

        :param auth_secret_name: The manifest's ``authSecretName``, or None.
        :returns: The Secret, or None if no name was given.
        :raises SAMVectorsearchBrokerError: If the user may use no Secret of that name.
        """
        if not auth_secret_name:
            return None
        secret: Optional[Secret] = None
        if self.user_profile:
            secret = resolve_secret(auth_secret_name, self.user_profile)
        if secret is None:
            raise SAMVectorsearchBrokerError(
                f"Secret '{auth_secret_name}' not found in the account of {self.user_profile}, or not yours to use.",
                thing=self.kind,
            )
        return secret

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to a dict of Django model fields.

        The dict still has ``vectorstore_name`` and ``auth_secret_name``, which are not fields of the model. The caller
        removes them, and resolves them to the ``vectorstore`` and ``auth_secret`` foreign keys.

        :returns: The values, keyed by snake_case name.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMVectorsearchBrokerError: If the manifest's configuration cannot be converted to a dict.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not loaded for {self.kind} broker. Cannot convert to Django ORM.", thing=self.kind
            )
        metadata = super().manifest_to_django_orm()

        config_dump = self.manifest.spec.config.model_dump()
        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            raise SAMVectorsearchBrokerError(
                f"Failed to convert {self.kind} {self.manifest.metadata.name} to dict. Got {type(config_dump)}",
                thing=self.kind,
            )
        retval = {
            **metadata,
            **config_dump,
        }
        logger.debug(
            "converted manifest to Django ORM dict: %s",
            retval,
        )

        return retval

    @camel_case()
    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the Vectorsearch to a manifest dict, including its status.

        The ``vectorstore`` and ``auth_secret`` foreign keys become the names ``vectorstoreName`` and
        ``authSecretName``. It is the inverse of :meth:`manifest_to_django_orm`.

        :returns: The manifest, with camelCase keys, or None if the broker has no Vectorsearch.
        :raises SAMBrokerNotReadyError: If the broker has no account or no user profile.
        """
        if not self.account:
            raise SAMBrokerNotReadyError(
                f"Account not loaded for {self.kind} broker. Cannot convert Django ORM to manifest dict.",
                thing=self.kind,
            )
        if not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"User profile not loaded for {self.kind} broker. Cannot convert Django ORM to manifest dict.",
                thing=self.kind,
            )
        if not self.vectorsearch:
            logger.warning(
                "called without a Vectorsearch. This could affect broker operations.",
            )
            return None
        vectorsearch_dict = model_to_dict(self.vectorsearch)
        vectorsearch_dict.pop("id")
        vectorsearch_dict.pop("name")
        vectorsearch_dict.pop("description")
        vectorsearch_dict.pop("version", None)
        vectorsearch_dict.pop("vectorstore", None)
        vectorsearch_dict.pop("auth_secret", None)
        vectorsearch_dict["vectorstore_name"] = self.vectorsearch.vectorstore.name
        vectorsearch_dict["auth_secret_name"] = (
            self.vectorsearch.auth_secret.name if self.vectorsearch.auth_secret else None
        )

        meta = SAMVectorsearchMetadata(
            name=self.vectorsearch.name,
            description=self.vectorsearch.description,
            version=self.vectorsearch.version,
            tags=self.vectorsearch.tags_list,
            annotations=self.vectorsearch.annotations,
        )
        spec_config = SAMVectorsearchSpecConfig(**vectorsearch_dict)
        spec = SAMVectorsearchSpec(
            sharing=self.vectorsearch.sharing,  # type: ignore[arg-type]
            config=spec_config,
        )
        status = SAMVectorsearchStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=self.vectorsearch.record_locator,
            created=required(self.vectorsearch.created_at, "vectorsearch.created_at"),
            modified=required(self.vectorsearch.updated_at, "vectorsearch.updated_at"),
        )
        model = SAMVectorsearch(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=spec,
            status=status,
        )

        logger.debug(
            "converted Vectorsearch %s to manifest dict: %s",
            self.vectorsearch.name,
            model.model_dump(),
        )
        return model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """
        The class name and the instance's id, formatted for the log.

        :returns: The name, e.g. ``SAMVectorsearchBroker[4381]``.
        """
        class_name = f"{SAMVectorsearchBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """
        The manifest kind: Vectorsearch.

        :returns: :data:`~smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.const.MANIFEST_KIND`.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMVectorsearch]:
        """
        The manifest, which is built once, and then kept.

        It is built from the manifest data that the client sent, as a Pydantic model. If there is none, it is converted
        from the Vectorsearch that the broker already read, as a dict: see :meth:`django_orm_to_manifest_dict`.

        :returns: The manifest, or None if there is neither manifest data nor a Vectorsearch.
        :raises SAMVectorsearchBrokerError: If the manifest that was kept is not a :class:`SAMVectorsearch`.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMVectorsearch):
                raise SAMVectorsearchBrokerError("Cached manifest is not a SAMVectorsearch instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            logger.debug(
                "initializing %s from manifest data with name %s",
                self.kind,
                (self.manifest_metadata or {}).get(SAMMetadataKeys.NAME.value, "unknown"),
            )
            self._manifest = SAMVectorsearch.model_validate(self.manifest_sections)
            return self._manifest
        if self._vectorsearch:
            self._manifest = self.django_orm_to_manifest_dict()  # type: ignore
            if self._manifest:
                logger.debug(
                    "initialized from manifest data for existing Vectorsearch %s with name %s",
                    self._vectorsearch,
                    self._vectorsearch.name,
                )
                return self._manifest
        else:
            logger.debug(
                "could not initialize",
            )
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """
        Clear the cached Vectorsearch, and the user's cached list of Vectorsearches.

        The parent class then clears its own caches.
        """
        logger.debug("called.")

        # the cached Vectorsearch.
        Vectorsearch.get_cached_object(pk=self.vectorsearch.id, invalidate=True)  # type: ignore

        # the user's cached list of Vectorsearches.
        Vectorsearch.get_cached_objects(user_profile=self.user_profile, invalidate=True)

        return super().cache_invalidations()

    ORMMetaModelClass = Vectorsearch
    """The Django model that holds the resource's name and owner."""

    @property
    def ORMModelClass(self) -> Type[Vectorsearch]:
        """
        The Django model of the kind.

        :returns: :class:`~smarter.apps.backoffice.vectorsearch.models.Vectorsearch`.
        """
        return Vectorsearch

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest.

        The example searches a Vectorstore of embeddings of Netflix's writers, by similarity.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The manifest, with placeholder status values.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)

        meta_data = SAMVectorsearchMetadata(
            name="example_vectorsearch",
            description=(
                "This is an example vectorsearch manifest generated by the SAMVectorsearchBroker. "
                "It serves as a template for creating your own vectorsearch manifests."
            ),
            version="1.0.0",
            tags=["example", "template", "rag"],
            annotations={
                "color": "blue",
                "purpose": "rag-retrieval",
            },
        )
        config = SAMVectorsearchSpecConfig(
            vectorstore_name="netflix_writers_embeddings",
            auth_secret_name=None,
            search_type=VectorsearchSearchType.SIMILARITY,
            k=4,
            score_threshold=None,
            fetch_k=None,
            lambda_mult=None,
            metadata_filter={"source": "netflix_writers"},
            is_enabled=True,
        )

        spec = SAMVectorsearchSpec(
            config=config,
        )
        status = SAMVectorsearchStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMVectorsearch(
            apiVersion=self.api_version, kind=self.kind, metadata=meta_data, spec=spec, status=status
        )

        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Vectorsearches of the user's account that the user may read, optionally filtered by name.

        At most :data:`MAX_RESULTS` are returned, in order of name.

        :param request: The request.
        :param args: Not used.
        :param kwargs: The command's parameters: optionally a ``name``, and a selector of annotations.
        :returns: The Vectorsearches, and the titles of their columns.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMVectorsearchBrokerError: If a Vectorsearch cannot be serialized.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        items: list[SmarterDictType] = []
        name = kwargs.get(SAMMetadataKeys.NAME.value, None)
        name = self.clean_cli_param(param=name, param_name="name", url=self.smarter_build_absolute_uri(request))

        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")

        # generate a QuerySet of Vectorsearch objects that match our search criteria
        if name:
            vectorsearches = Vectorsearch.objects.filter(user_profile__account=self.account, name=name)
        else:
            vectorsearches = Vectorsearch.objects.filter(user_profile__account=self.account)
        vectorsearches = self.filter_by_annotation_selector(vectorsearches, kwargs)
        vectorsearches = vectorsearches.with_read_permission_for(self.user_profile.user).order_by("name")[:MAX_RESULTS]
        logger.debug(
            "found %s Vectorsearches for account %s",
            vectorsearches.count(),
            self.account,
        )

        # iterate over the QuerySet and use a serializer to create a model dump for each Vectorsearch
        for vectorsearch in vectorsearches:
            try:
                model_dump = VectorsearchSerializer(vectorsearch).data
                if not model_dump:
                    raise SAMVectorsearchBrokerError(
                        f"Model dump failed for {self.kind} {vectorsearch.name}", thing=self.kind, command=command
                    )
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                logger.error(
                    "failed to serialize %s %s",
                    self.kind,
                    vectorsearch.name,
                    exc_info=True,
                )
                raise SAMVectorsearchBrokerError(
                    f"Failed to serialize {self.kind} {vectorsearch.name}", thing=self.kind, command=command
                ) from e
        data: SmarterDictType = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=VectorsearchSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the Vectorsearch from the manifest.

        The fields that a manifest may not set, such as ``id``, are left out. The names of the Vectorstore and the
        Secret are resolved to foreign keys, and the tags are set separately, because a ``TaggableManager`` manages
        them. The Vectorsearch is validated before it is saved, and everything is saved in one transaction.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker is not ready, or has no manifest.
        :raises SAMVectorsearchBrokerError: If the Vectorsearch is not valid or cannot be saved, or the manifest names a
            Vectorstore or a Secret that the user may not use.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        manifest = self._manifest_ready_to_apply(command)
        if not isinstance(self.vectorsearch, Vectorsearch):
            raise SAMVectorsearchBrokerError(f"Vectorsearch {self.name} not found", thing=self.kind, command=command)
        with transaction.atomic():
            readonly_fields = ["id", "created_at", "updated_at", "tags"]
            try:
                data = self.manifest_to_django_orm()
                tags = data.get("tags", [])
                vectorstore_name = data.pop("vectorstore_name", None)
                auth_secret_name = data.pop("auth_secret_name", None)
                for field in readonly_fields:
                    data.pop(field, None)
                for key, value in data.items():
                    setattr(self.vectorsearch, key, value)
                self.vectorsearch.vectorstore = self.resolve_vectorstore(vectorstore_name)
                self.vectorsearch.auth_secret = self.resolve_auth_secret(auth_secret_name)
                if self.vectorsearch.user_profile != self.user_profile:
                    raise SAMVectorsearchBrokerError(
                        f"User profile mismatch for {self.kind} {manifest.metadata.name}",
                        thing=self.kind,
                        command=command,
                    )
                self.vectorsearch.full_clean()
                self.vectorsearch.save()
                self._set_vectorsearch_tags(self.vectorsearch, manifest, tags)
                self.vectorsearch.refresh_from_db()
            except Exception as e:
                logger.error(
                    "failed to save %s %s owned by %s. Error: %s",
                    self.kind,
                    manifest.metadata.name,
                    self.user_profile,
                    e,
                    exc_info=True,
                )
                raise SAMVectorsearchBrokerError(
                    f"Failed to apply {self.kind} {manifest.metadata.name}", thing=self.kind, command=command
                ) from e

            # the transaction is committed when this block ends.
            self.cache_invalidations()
            return self.json_response_ok(command=command, data=self.command_result())

    def _manifest_ready_to_apply(self, command: SmarterJournalCliCommands) -> SAMVectorsearch:
        """
        Return the manifest that :meth:`apply` applies, after checking that it can be applied.

        :param command: The command that is being processed.
        :returns: The manifest, with its spec.
        :raises SAMBrokerNotReadyError: If the broker is not ready, or has no manifest or no spec.
        """
        if not self.ready:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        manifest = self.manifest
        if not manifest:
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        if not manifest.spec:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} manifest spec not found", thing=self.kind, command=command
            )
        return manifest

    def _set_vectorsearch_tags(self, vectorsearch: Vectorsearch, manifest: SAMVectorsearch, tags: list[str]) -> None:
        """
        Replace the Vectorsearch's tags with the manifest's.

        A failure is logged, not raised.

        :param vectorsearch: The Vectorsearch, already saved.
        :param manifest: The manifest that :meth:`apply` applies.
        :param tags: The manifest's tags.
        """
        # tags has been seen, occasionally, to be a list, which has no set(). A failure to set the tags is logged here,
        # so that it doesn't undo the save.
        try:
            if not isinstance(vectorsearch.tags, (TaggableManager, _TaggableManager)):
                logger.warning(
                    "vectorsearch.tags is a list instead of a TaggableManager for %s %s "
                    "owned by %s. This is unexpected and may indicate an issue with the Vectorsearch "
                    "model definition or the database state. Tags=%s",
                    self.kind,
                    manifest.metadata.name,
                    self.user_profile,
                    tags,
                )
            else:
                vectorsearch.tags.set(tags)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "failed to set tags for %s %s owned by %s. Tags=%s. Error: %s",
                self.kind,
                manifest.metadata.name,
                self.user_profile,
                tags,
                e,
                exc_info=True,
            )

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Reject the ``prompt`` command, because a Vectorsearch cannot be prompted.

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
        Return the Vectorsearch as a manifest, including its status.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If there is no Vectorsearch with this name that the user may read.
        :raises SAMVectorsearchBrokerError: If the Vectorsearch cannot be converted to a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._vectorsearch = self.readable_by_name(Vectorsearch, self.vectorsearch)  # type: ignore[assignment]
        if self.vectorsearch:
            try:
                data = self.django_orm_to_manifest_dict()
                return self.json_response_ok(command=command, data=data)
            except Exception as e:
                logger.error(
                    "failed to describe %s %s",
                    self.kind,
                    self.name,
                    exc_info=True,
                )
                raise SAMVectorsearchBrokerError(
                    f"Failed to describe {self.kind} {self.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    @classmethod
    def dependents(cls, instance: Vectorsearch) -> SAMDependents:
        """
        Return the resources that depend on a Vectorsearch.

        They are the LLMClients that list it in their manifest's ``spec.vectorsearches``.

        :param instance: The Vectorsearch.
        :returns: The LLMClients, with their kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import (
            LLMClient,
            LLMClientVectorsearches,
        )

        llmclients = LLMClient.objects.filter(
            id__in=LLMClientVectorsearches.objects.filter(vectorsearch=instance).values("llmclient_id")
        )
        return [(SAMKinds.LLM_CLIENT.value, llmclients)]

    @classmethod
    def references(cls, instance: Vectorsearch) -> SAMDependents:
        """
        Return the resources that a Vectorsearch references: its Vectorstore, and its Secret, if it has one.

        :param instance: The Vectorsearch.
        :returns: The Vectorstore and the Secret, each with its kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        return [
            (SAMKinds.VECTORSTORE.value, VectorstoreMeta.objects.filter(pk=instance.vectorstore_id)),  # type: ignore[attr-defined]
            (
                SAMKinds.SECRET.value,
                Secret.objects.filter(pk=instance.auth_secret_id) if instance.auth_secret_id else Secret.objects.none(),
            ),
        ]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return no brokers, whether or not LLMClients use the Vectorsearch.

        :meth:`dependents` finds those LLMClients, but this method doesn't call it. The check in :meth:`delete` relies
        on this method, so it doesn't refuse to delete a Vectorsearch that an LLMClient uses.

        :returns: An empty list.
        """
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Vectorsearch, after clearing its caches.

        LLMClients that list the Vectorsearch lose it: see :meth:`dependencies`.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: An empty response.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user has no such Vectorsearch.
        :raises SAMVectorsearchBrokerError: If the Vectorsearch cannot be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        if self.vectorsearch:
            try:
                self.cache_invalidations()
                self.vectorsearch.delete()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                logger.error(
                    "failed to delete %s %s",
                    self.kind,
                    self.name,
                    exc_info=True,
                )
                raise SAMVectorsearchBrokerError(
                    f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Reject the ``deploy`` command, because a Vectorsearch can be used as soon as it is applied.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Reject the ``undeploy`` command, because a Vectorsearch is not deployed.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: Nothing, because it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an empty ``logs`` response, because a Vectorsearch has no logs.

        :param request: The request.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: The response.
        """
        return self.json_response_logs()
