# pylint: disable=W0718,C0302
"""
The broker of the kind Orchestrator, which carries out the commands of the cli and the api on its manifests.

:class:`SAMOrchestratorBroker` applies a manifest to the database, and builds a manifest from it. The harnesses of a
manifest are rows of their own (:class:`~smarter.apps.backoffice.orchestrator.models.OrchestratorHarness`), which
:meth:`SAMOrchestratorBroker.sync_harnesses` makes equal to the manifest's list.
"""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.forms.models import model_to_dict
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.backoffice.orchestrator.enum import HarnessRole, OrchestrationStrategy
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.metadata import (
    SAMOrchestratorMetadata,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.model import (
    SAMOrchestrator,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec import (
    SAMOrchestratorHarnessConfig,
    SAMOrchestratorSpec,
    SAMOrchestratorSpecConfig,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.status import (
    SAMOrchestratorStatus,
)
from smarter.apps.backoffice.orchestrator.models import (
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import User
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.apps.frontoffice.llmclient.lookup import find_llmclient
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,  # adjust to actual location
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
    __name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The most Orchestrators that the ``get`` command returns."""


class SAMOrchestratorBrokerError(SAMBrokerError):
    """Raised when the broker cannot carry out a command, e.g. because a harness's LLMClient does not exist."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter API Orchestrator Manifest Broker Error"


class OrchestratorSerializer(ModelSerializer):
    """Serialize every field of an Orchestrator, for the ``get`` command."""

    # pylint: disable=C0115
    class Meta:
        model = Orchestrator
        fields = "__all__"


class SAMOrchestratorBroker(AbstractBroker[Orchestrator, Orchestrator]):
    """
    Apply, get, describe and delete Orchestrators, from their manifests.

    The api chooses it for the kind ``Orchestrator``, and calls the method that is named after the command. ``prompt``,
    ``deploy`` and ``undeploy`` are not implemented, and ``logs`` is empty. An Orchestrator is run through the REST api
    instead: see :class:`~smarter.apps.backoffice.orchestrator.api.v1.views.views.OrchestrationRunsView`.

    :meth:`apply` saves the Orchestrator and its harnesses in one transaction, so a manifest that names an LLMClient
    that does not exist changes nothing.

    .. code-block:: python

        broker = SAMOrchestratorBroker(request, user_profile=user_profile, manifest=parse_manifest(manifest_text))
        response = broker.apply(request)
    """

    # override the base abstract manifest model with the Orchestrator model
    _manifest: Optional[SAMOrchestrator] = None
    _pydantic_model: Type[SAMOrchestrator] = SAMOrchestrator
    _orchestrator: Optional[Orchestrator] = None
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
    def SerializerClass(self) -> Type[OrchestratorSerializer]:
        """Return the serializer of the ``get`` command, :class:`OrchestratorSerializer`."""
        return OrchestratorSerializer

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can carry out a command.

        It is ready once its base class is, and it has a manifest or an account. The first time, the ``broker_ready``
        signal is sent.

        :returns: True if it is ready.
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
    def orchestrator(self) -> Optional[Orchestrator]:
        """
        Return the Orchestrator that the broker works on.

        It is read from the database, by the user profile and the name, and not from the cache, because the broker may
        be about to change it. Only :meth:`apply` creates one.

        :returns: The Orchestrator, or None if it does not exist.
        """
        if self._orchestrator:
            return self._orchestrator

        try:
            # read the database, not the cache: a broker writes this orchestrator, so it must be current.
            # get_cached_object(invalidate=True) was current too, but it also emptied the cache that
            # every other reader of this orchestrator uses, each time a broker was built.
            self._orchestrator = (
                Orchestrator.objects.prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
                .get(user_profile=self.user_profile, name=self.name)
            )
            logger.debug(
                "retrieved existing Orchestrator instance %s owned by %s from database.",
                self._orchestrator,
                self.user_profile,
            )
            return self._orchestrator
        except Orchestrator.DoesNotExist:
            self._orchestrator = None

        logger.debug("%s %s not found for user_profile %s", self.kind, self.name, self.user_profile)
        return self._orchestrator

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Return the fields of the Orchestrator model that the manifest sets.

        The ``harnesses`` are left out: they are rows of another model, which :meth:`sync_harnesses` writes once the
        Orchestrator is saved.

        :returns: The fields, by name.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMOrchestratorBrokerError: If the manifest's ``config`` cannot be converted.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not loaded for {self.kind} broker. Cannot convert to Django ORM.", thing=self.kind
            )
        metadata = super().manifest_to_django_orm()

        config_dump = self.manifest.spec.config.model_dump(mode="json")
        config_dump.pop("harnesses", None)
        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            raise SAMOrchestratorBrokerError(
                f"Failed to convert {self.kind} {self.manifest.metadata.name} to dict. Got {type(config_dump)}",
                thing=self.kind,
            )
        retval = {
            **metadata,
            **config_dump,
        }
        logger.debug(
            "converted the manifest to the fields: %s",
            ", ".join(retval),
        )

        return retval

    def resolve_harness_llmclient(self, harness_config: SAMOrchestratorHarnessConfig) -> LLMClient:
        """
        Return the LLMClient that a harness names, which the Orchestrator's owner may read.

        With ``accountNumber``, the LLMClient of that name in that account, e.g. a department's assistant for an
        organization's executives. Without it, the nearest LLMClient of that name in the owner's account tree
        (:func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`). See ADR-037.

        :param harness_config: The harness, from the manifest.
        :returns: The LLMClient.
        :raises SAMOrchestratorBrokerError: If there is no such LLMClient, or the owner may not read it.
        """
        name = harness_config.llmClientName
        account_number = harness_config.accountNumber
        reader = self.user if isinstance(self.user, User) else None
        llmclient = find_llmclient(name, account_number, self.user_profile, reader)
        if llmclient is not None:
            return llmclient
        if account_number is None:
            raise SAMOrchestratorBrokerError(
                f"LLMClient '{name}' not found for account {self.account}", thing=self.kind
            )
        # the same message whether it is missing or not readable: a name in another account is not disclosed.
        raise SAMOrchestratorBrokerError(
            f"LLMClient '{name}' not found in account {account_number}, or you may not read it", thing=self.kind
        )

    def harness_account_number(self, membership: OrchestratorHarness) -> Optional[str]:
        """
        Return the account number that a harness of the manifest needs, if any.

        :param membership: The harness.
        :returns: The account number of its LLMClient, or None if that is the Orchestrator's own account.
        """
        llmclient_account = membership.llmclient.user_profile.account  # type: ignore[union-attr]
        if self.account is not None and llmclient_account.pk == self.account.pk:
            return None
        return llmclient_account.account_number

    def sync_harnesses(self) -> None:
        """
        Make the Orchestrator's harnesses equal to those of the manifest.

        A harness that the manifest lists is created or updated, and one that it doesn't list is deleted. Harnesses are
        matched by their LLMClient. Call it in the transaction of :meth:`apply`, after the Orchestrator was saved.

        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMOrchestratorBrokerError: If the Orchestrator is not saved, or a harness names an LLMClient that does
            not exist or that the owner may not read.
        """
        if not self.manifest or not self.manifest.spec:
            raise SAMBrokerNotReadyError(
                f"Manifest not loaded for {self.kind} broker. Cannot sync harnesses.", thing=self.kind
            )
        if not isinstance(self.orchestrator, Orchestrator) or not self.orchestrator.pk:
            raise SAMOrchestratorBrokerError(
                f"Orchestrator {self.name} is not saved. Cannot sync harnesses.", thing=self.kind
            )

        harness_configs: list[SAMOrchestratorHarnessConfig] = self.manifest.spec.config.harnesses
        seen_llmclient_ids = set()

        for harness_config in harness_configs:
            llmclient = self.resolve_harness_llmclient(harness_config)

            OrchestratorHarness.objects.update_or_create(
                orchestrator=self.orchestrator,
                llmclient=llmclient,
                defaults={
                    "role": harness_config.role.value,
                    "execution_order": harness_config.executionOrder,
                    "is_active": harness_config.isActive,
                    "config": harness_config.config,
                },
            )
            seen_llmclient_ids.add(llmclient.id)

        memberships = OrchestratorHarness.objects.filter(orchestrator=self.orchestrator)
        stale = memberships.exclude(llmclient_id__in=seen_llmclient_ids)
        stale_count = stale.count()
        if stale_count:
            logger.debug(
                "removing %s stale harness(es) for %s not present in manifest",
                stale_count,
                self.orchestrator.name,
            )
            stale.delete()

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Return the manifest of the Orchestrator, as a dict with camelCase keys.

        It is what ``smarter describe`` prints. The keys of the manifest's models are camelCase already. The dict isn't
        converted with ``to_camel_case()``, which would also rename the keys that the user chose, in a harness's
        ``config`` and in the annotations.

        :returns: The dump of :meth:`django_orm_to_manifest`, or None if there is no Orchestrator.
        """
        manifest = self.django_orm_to_manifest()
        if manifest is None:
            return None
        return manifest.model_dump()

    def django_orm_to_manifest(self) -> Optional[SAMOrchestrator]:
        """
        Return the manifest of the Orchestrator, built from the database.

        Its harnesses are in execution order.

        :returns: The manifest, or None if there is no Orchestrator.
        :raises SAMBrokerNotReadyError: If the broker has no account or no user profile.
        :raises SAMOrchestratorBrokerError: If the Orchestrator cannot be converted.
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
        if not self.orchestrator:
            logger.warning(
                "called without an Orchestrator. This could affect broker operations.",
            )
            return None
        orchestrator_dict = model_to_dict(self.orchestrator)
        orchestrator_dict = self.to_camel_case(orchestrator_dict)
        if not isinstance(orchestrator_dict, dict):
            raise SAMOrchestratorBrokerError(
                f"Failed to convert {self.kind} {self.orchestrator.name} to dict", thing=self.kind
            )
        orchestrator_dict.pop("id", None)
        orchestrator_dict.pop("name", None)
        orchestrator_dict.pop("description", None)
        orchestrator_dict.pop("version", None)
        # raw m2m pk list from model_to_dict() — the "harnesses" block built
        # below is the manifest-shaped equivalent, with role/order/config attached.
        orchestrator_dict.pop("llmClients", None)
        # fields owned by status, not spec — model_to_dict() pulls these in
        # via to_camel_case() but SAMOrchestratorSpec doesn't accept them.
        for status_field in ("userProfile", "createdAt", "updatedAt", "recordLocator"):
            orchestrator_dict.pop(status_field, None)

        memberships = OrchestratorHarness.objects.filter(orchestrator=self.orchestrator)
        memberships = memberships.select_related("llmclient__user_profile__account").order_by("execution_order")
        harnesses = [
            SAMOrchestratorHarnessConfig(
                llmClientName=membership.llmclient.name,
                accountNumber=self.harness_account_number(membership),
                role=HarnessRole(membership.role),
                executionOrder=membership.execution_order,
                isActive=membership.is_active,
                config=membership.config,
            )
            for membership in memberships
        ]
        orchestrator_dict["harnesses"] = [harness.model_dump(mode="json") for harness in harnesses]

        meta = SAMOrchestratorMetadata(
            name=self.orchestrator.name,
            description=self.orchestrator.description,
            version=self.orchestrator.version,
            tags=self.orchestrator.tags_list,
            annotations=self.orchestrator.annotations,
        )
        spec_config = SAMOrchestratorSpecConfig(**orchestrator_dict)
        spec = SAMOrchestratorSpec(
            sharing=self.orchestrator.sharing,  # type: ignore[arg-type]
            config=spec_config,
        )
        status = SAMOrchestratorStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=self.orchestrator.record_locator,
            created=required(self.orchestrator.created_at, "orchestrator.created_at"),
            modified=required(self.orchestrator.updated_at, "orchestrator.updated_at"),
        )
        model = SAMOrchestrator(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=spec,
            status=status,
        )

        logger.debug(
            "converted Orchestrator %s to a manifest with %s harnesses",
            self.orchestrator.name,
            len(harnesses),
        )
        return model

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the name of the class and the id of the broker, formatted for the log."""
        class_name = f"{SAMOrchestratorBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """Return the kind of the manifests that the broker handles, ``Orchestrator``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMOrchestrator]:
        """
        Return the manifest that the broker works on.

        It is validated from the data that the broker was given. Without any, it is built from the Orchestrator that the
        broker has already read from the database.

        :returns: The manifest, or None if there is neither.
        :raises SAMOrchestratorBrokerError: If the manifest that the broker holds is not a
            :class:`~smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.model.SAMOrchestrator`.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMOrchestrator):
                raise SAMOrchestratorBrokerError("Cached manifest is not a SAMOrchestrator instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            logger.debug(
                "initializing %s from manifest data with name %s",
                self.kind,
                (self.manifest_metadata or {}).get(SAMMetadataKeys.NAME.value, "unknown"),
            )
            self._manifest = SAMOrchestrator.model_validate(self.manifest_sections)
            return self._manifest
        if self._orchestrator:
            self._manifest = self.django_orm_to_manifest()
            if self._manifest:
                logger.debug(
                    "initialized from manifest data for existing Orchestrator %s with name %s",
                    self._orchestrator,
                    self._orchestrator.name,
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
        Clear the cached Orchestrator, and the cached list of the user profile's Orchestrators.

        :meth:`apply` and :meth:`delete` call it.
        """
        logger.debug("called.")

        # 1.) invalidate the Orchestrator cache itself.
        Orchestrator.get_cached_object(pk=self.orchestrator.id, invalidate=True)  # type: ignore

        # 2.) invalidate list-level caches for this user_profile.
        Orchestrator.get_cached_objects(user_profile=self.user_profile, invalidate=True)

        return super().cache_invalidations()

    ORMMetaModelClass = Orchestrator
    """The Django ORM model that holds the resource's name and owner: :class:`Orchestrator`."""

    @property
    def ORMModelClass(self) -> Type[Orchestrator]:
        """Return the Django model of the resource, :class:`~smarter.apps.backoffice.orchestrator.models.Orchestrator`."""
        return Orchestrator

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest: a supervisor, with one planner and one executor.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response, whose data is the manifest.
        """

        command = SmarterJournalCliCommands(self.example_manifest.__name__)

        meta_data = SAMOrchestratorMetadata(
            name="example_orchestrator",
            description="This is an example orchestrator manifest generated by the SAMOrchestratorBroker. It serves as a template for creating your own orchestrator manifests.",
            version="1.0.0",
            tags=["example", "template", "agentic"],
            annotations={
                "pattern": "supervisor-worker",
            },
        )

        config = SAMOrchestratorSpecConfig(
            strategy=OrchestrationStrategy.SUPERVISOR,
            maxIterations=10,
            isActive=True,
            harnesses=[
                SAMOrchestratorHarnessConfig(
                    llmClientName="example-planner-client",
                    role=HarnessRole.PLANNER,
                    executionOrder=0,
                    isActive=True,
                    config={"temperature": 0.2},
                ),
                SAMOrchestratorHarnessConfig(
                    llmClientName="example-executor-client",
                    role=HarnessRole.EXECUTOR,
                    executionOrder=1,
                    isActive=True,
                    config={"temperature": 0.7},
                ),
            ],
        )

        spec = SAMOrchestratorSpec(config=config)
        status = SAMOrchestratorStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMOrchestrator(
            apiVersion=self.api_version, kind=self.kind, metadata=meta_data, spec=spec, status=status
        )

        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Orchestrators of the user's account that the user may read, as a ``get`` cli response.

        Filtered by the ``name`` kwarg when given, and by the request's annotation selector; at
        most ``MAX_RESULTS``, ordered by name.

        :param request: The request.
        :returns: The response: the Orchestrators' column titles and camel-cased serialized rows.
        :raises SAMBrokerNotReadyError: when the broker has no user profile.
        :raises SAMOrchestratorBrokerError: when an Orchestrator cannot be serialized.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        items: list[SmarterDictType] = []
        name = kwargs.get(SAMMetadataKeys.NAME.value, None)
        name = self.clean_cli_param(param=name, param_name="name", url=self.smarter_build_absolute_uri(request))

        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")

        if name:
            orchestrators = Orchestrator.objects.filter(user_profile__account=self.account, name=name)
        else:
            orchestrators = Orchestrator.objects.filter(user_profile__account=self.account)
        orchestrators = self.filter_by_annotation_selector(orchestrators, kwargs)
        orchestrators = orchestrators.with_read_permission_for(self.user_profile.user).order_by("name")[:MAX_RESULTS]
        logger.debug(
            "found %s Orchestrators for account %s",
            orchestrators.count(),
            self.account,
        )

        for orchestrator in orchestrators:
            try:
                model_dump = OrchestratorSerializer(orchestrator).data
                if not model_dump:
                    raise SAMOrchestratorBrokerError(
                        f"Model dump failed for {self.kind} {orchestrator.name}", thing=self.kind, command=command
                    )
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                logger.error(
                    "failed to serialize %s %s",
                    self.kind,
                    orchestrator.name,
                    exc_info=True,
                )
                raise SAMOrchestratorBrokerError(
                    f"Failed to serialize {self.kind} {orchestrator.name}", thing=self.kind, command=command
                ) from e
        data: SmarterDictType = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=OrchestratorSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the Orchestrator that the manifest describes, with its harnesses and tags.

        The Orchestrator and its harnesses are created or changed in one transaction, or not at all. The caches are
        cleared afterwards.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response, whose data is the result of the command.
        :raises SAMBrokerNotReadyError: If the broker is not ready, or has no manifest.
        :raises SAMOrchestratorBrokerError: If the Orchestrator cannot be saved, e.g. because a harness names an
            LLMClient that does not exist.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        manifest = self._manifest_ready_to_apply(command)
        orchestrator = self.orchestrator
        is_new = orchestrator is None
        if orchestrator is None:
            orchestrator = Orchestrator(user_profile=self.user_profile)
        with transaction.atomic():
            readonly_fields = ["id", "created_at", "updated_at", "tags"]
            try:
                data = self.manifest_to_django_orm()
                tags = data.get("tags", [])
                for field in readonly_fields:
                    data.pop(field, None)
                for key, value in data.items():
                    setattr(orchestrator, key, value)
                if orchestrator.user_profile != self.user_profile:
                    raise SAMOrchestratorBrokerError(
                        f"User profile mismatch for {self.kind} {manifest.metadata.name}",
                        thing=self.kind,
                        command=command,
                    )
                orchestrator.save()
                self._orchestrator = orchestrator
                self.sync_harnesses()
                self._set_orchestrator_tags(orchestrator, manifest, tags)
                orchestrator.refresh_from_db()
            except Exception as e:
                if is_new:
                    # the transaction is rolled back, so the new Orchestrator's row doesn't exist.
                    self._orchestrator = None
                logger.error(
                    "failed to save %s %s owned by %s",
                    self.kind,
                    manifest.metadata.name,
                    self.user_profile,
                    exc_info=True,
                )
                raise SAMOrchestratorBrokerError(
                    f"Failed to apply {self.kind} {manifest.metadata.name}", thing=self.kind, command=command
                ) from e

            self.cache_invalidations()
            return self.json_response_ok(command=command, data=self.command_result())

    def _manifest_ready_to_apply(self, command: SmarterJournalCliCommands) -> SAMOrchestrator:
        """
        Return the manifest that :py:meth:`apply` applies, after checking that it can be applied.

        :param command: The journal command, for errors.
        :returns: The broker's manifest, with its spec.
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

    def _set_orchestrator_tags(self, orchestrator: Orchestrator, manifest: SAMOrchestrator, tags: list[str]) -> None:
        """
        Set the Orchestrator's tags to the manifest's.

        A failure is logged, not raised.

        :param orchestrator: The Orchestrator, already saved.
        :param manifest: The manifest that :py:meth:`apply` applies.
        :param tags: The manifest's tags.
        """
        # Fix note: occasionally seeing AttributeError: 'list' object has no attribute 'set'
        # in the logs, which is why this is wrapped in a try/except block.
        try:
            if not isinstance(orchestrator.tags, (TaggableManager, _TaggableManager)):
                logger.warning(
                    "orchestrator.tags is a list instead of a TaggableManager for %s %s owned by %s. This is unexpected and may indicate an issue with the Orchestrator model definition or the database state.",
                    self.kind,
                    manifest.metadata.name,
                    self.user_profile,
                )
            else:
                orchestrator.tags.set(tags)
        # pylint: disable=broad-except
        except Exception:
            logger.error(
                "failed to set tags for %s %s owned by %s",
                self.kind,
                manifest.metadata.name,
                self.user_profile,
                exc_info=True,
            )

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: an Orchestrator is prompted by starting a run.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Orchestrator named by the broker as a manifest.

        :param request: The request.
        :returns: The response, whose data is the manifest.
        :raises SAMBrokerNotReadyError: when the broker has no name.
        :raises SAMBrokerNotFoundError: when there is no such Orchestrator.
        :raises SAMOrchestratorBrokerError: when the manifest cannot be built.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._orchestrator = self.readable_by_name(Orchestrator, self.orchestrator)  # type: ignore[assignment]
        if self.orchestrator:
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
                raise SAMOrchestratorBrokerError(
                    f"Failed to describe {self.kind} {self.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    @classmethod
    def dependents(cls, instance: Orchestrator) -> SAMDependents:
        """
        Return the resources that refer to an Orchestrator.

        There are none.

        :param instance: The Orchestrator.
        :returns: An empty list.
        """
        return []

    @classmethod
    def references(cls, instance: Orchestrator) -> SAMDependents:
        """
        Return the resources that an Orchestrator refers to: the LLMClients of its harnesses.

        :param instance: The Orchestrator.
        :returns: The kind and the queryset of its LLMClients.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        return [(SAMKinds.LLM_CLIENT.value, instance.llmclients.all())]  # type: ignore[attr-defined]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return the brokers of the resources that prevent the deletion of the Orchestrator.

        There are none.

        :returns: An empty list.
        """
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Orchestrator named by the broker, after invalidating its caches.

        :param request: The request.
        :returns: The response, with empty data.
        :raises SAMBrokerNotReadyError: when the broker has no name.
        :raises SAMBrokerNotFoundError: when there is no such Orchestrator.
        :raises SAMOrchestratorBrokerError: when the delete fails.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        if self.orchestrator:
            try:
                self.cache_invalidations()
                self.orchestrator.delete()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                logger.error(
                    "failed to delete %s %s",
                    self.kind,
                    self.name,
                    exc_info=True,
                )
                raise SAMOrchestratorBrokerError(
                    f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: an Orchestrator needs no deployment.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: an Orchestrator is never deployed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a ``logs`` response whose logs are empty: Orchestrators keep no logs.

        :param request: The request.
        :returns: The response, with empty logs.
        """
        return self.json_response_logs()
