# pylint: disable=W0718,C0302,R0904
"""
The broker of LLMHost manifests, which carries out the cli's commands for the kind.

- ``apply``: create or update the LLMHost from its manifest. It does not launch it.
- ``deploy``: launch the LLMHost on Kubernetes.
- ``undeploy``: destroy its Kubernetes resources. The model volume is kept, unless ``storage.retain`` is false.
- ``describe``: the manifest, with the status of the last status check.
- ``get``: the LLMHosts that the user may read.
- ``logs``: the inference server's recent logs.
- ``delete``: destroy its Kubernetes resources, including the model volume, then delete it.

The infrastructure worker does the work of deploy, undeploy and delete, so those commands return at once.
"""

import datetime
from typing import List, NoReturn, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.llmhost.caching import (
    invalidate_all_cached_llmhosts_for_user_profile,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.const import MANIFEST_KIND
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.metadata import (
    SAMLLMHostMetadata,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.model import SAMLLMHost
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.spec import (
    SAMLLMHostEngineConfig,
    SAMLLMHostModel,
    SAMLLMHostModelCapabilities,
    SAMLLMHostResources,
    SAMLLMHostSpec,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.status import (
    SAMLLMHostStatus,
)
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute
from smarter.apps.backoffice.llmhost.serializers import LLMHostSerializer
from smarter.apps.backoffice.llmhost.services import LLMHostService, LLMHostServiceError
from smarter.apps.backoffice.llmhost.services.compute import (
    cost_per_hour,
    pod_requests,
    resolve_compute,
)
from smarter.apps.backoffice.llmhost.services.engines import get_engine
from smarter.apps.backoffice.llmhost.services.exceptions import (
    LLMHOST_UNAVAILABLE_ERRORS,
    LLMHostComputeError,
    LLMHostConfigurationError,
)
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_with_pk,
)
from smarter.apps.core.secret.models import Secret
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
    __name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The most LLMHosts that the ``get`` command returns."""


def spec_to_django_orm(spec: SAMLLMHostSpec, name: str, compute: Optional[LLMHostCompute] = None) -> SmarterDictType:
    """
    Return the LLMHost fields of a spec: the spec itself, and copies of the parts that are queried and reported on.

    :param spec: The spec.
    :param name: The LLMHost's name, which is the served model name, unless the spec sets one.
    :param compute: The LLMHost's compute, from
        :func:`~smarter.apps.backoffice.llmhost.services.compute.resolve_compute`. Its name is stored in the spec, so
        that an LLMHost whose spec did not choose one keeps the one chosen for it.
    :returns: The model's fields, by name.
    """
    model = spec.model
    engine = get_engine(spec.engine.name)
    if compute is not None:
        spec = spec.model_copy(update={"compute": compute.name})
    return {
        # sharing is a field of its own.
        "spec": spec.model_dump(mode="json", exclude_none=True, exclude={"sharing"}),
        "compute": compute,
        "model_source": model.source,
        "model_repository": model.repository,
        "model_revision": model.revision or "",
        "model_task": model.task,
        "served_model_name": engine.served_name(spec, name),
        "license": model.license or "",
        "model_architecture": model.architecture or "",
        "parameter_count": model.parameterCount,
        "context_window": model.contextWindow,
        "embedding_dimensions": model.embeddingDimensions,
        "quantization": model.quantization,
        "supports_streaming": model.capabilities.streaming,
        "supports_function_calling": model.capabilities.functionCalling,
        "supports_vision": model.capabilities.vision,
        "supports_reasoning": model.capabilities.reasoning,
        "inference_engine": spec.engine.name,
        "api_format": spec.engine.apiFormat,
        "gpu_type": compute.gpu_type if compute is not None and spec.resources.gpuCount else "",
        "gpu_count": spec.resources.gpuCount,
        "vram_required_gb": spec.resources.vramRequiredGb,
        "replicas": spec.scaling.replicas,
        "cost_per_hour": cost_per_hour(pod_requests(spec), compute),
    }


class SAMLLMHostBrokerError(SAMBrokerError):
    """Base exception for Smarter API LLMHost Broker handling."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter API LLMHost Manifest Broker Error"


class SAMLLMHostBroker(AbstractBroker[LLMHost, LLMHost]):
    """
    Broker for :py:class:`SAM <smarter.apps.core.manifest.models.AbstractSAMMetadataBase>` LLMHost manifests.

    It converts between LLMHost manifests and the :class:`~smarter.apps.backoffice.llmhost.models.LLMHost`
    Django ORM model, and delegates the LLMHost's lifecycle to
    :class:`~smarter.apps.backoffice.llmhost.services.LLMHostService`.
    """

    _manifest: Optional[SAMLLMHost] = None
    _pydantic_model: Type[SAMLLMHost] = SAMLLMHost
    deployable = True
    _llmhost: Optional[LLMHost] = None
    _service: Optional[LLMHostService] = None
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
        """Return the Django ORM model serializer class for the LLMHost."""
        return LLMHostSerializer

    @property
    def service(self) -> LLMHostService:
        """Return the LLMHost service."""
        if self._service is None:
            self._service = LLMHostService()
        return self._service

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can carry out a command: it has a manifest, or an account.

        The first time that it is, it sends the ``broker_ready`` signal.

        :returns: True if it can.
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
    def llmhost(self) -> Optional[LLMHost]:
        """
        Return the user's LLMHost with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._llmhost:
            return self._llmhost
        if not self.user_profile or not self.name:
            return None
        self._llmhost = LLMHost.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._llmhost

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the fields of an LLMHost, and choose its compute.

        :returns: The model's fields, by name.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        :raises SAMLLMHostBrokerError: If the compute doesn't exist, or no compute fits the LLMHost's resources.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        try:
            if self.user_profile is None:
                raise LLMHostComputeError("a user is required to choose a compute.")
            compute = resolve_compute(self.manifest.spec, self.user_profile)
        except LLMHostComputeError as e:
            raise SAMLLMHostBrokerError(f"{self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind) from e
        return {
            **super().manifest_to_django_orm(),
            **spec_to_django_orm(self.manifest.spec, self.manifest.metadata.name, compute),
        }

    def status_for(self, llmhost: LLMHost) -> SmarterDictType:
        """
        Return the LLMHost's state, as of its last status check.

        :param llmhost: The LLMHost.
        :returns: The fields of the manifest's ``status``. The API key is given as the name of its Secret.
        """
        return {
            "hostStatus": llmhost.status,
            "message": llmhost.status_message or None,
            "replicas": llmhost.replicas,
            "readyReplicas": llmhost.ready_replicas,
            "healthy": llmhost.last_health_ok,
            "endpoint": llmhost.endpoint_url or None,
            "publicUrl": llmhost.public_url or None,
            "apiKeySecret": llmhost.api_key_secret.name if llmhost.api_key_secret else None,
            "deployedAt": llmhost.deployed_at,
            "lastCheckedAt": llmhost.last_health_check_at,
            "uptimeHours": llmhost.uptime_hours,
            "estimatedCost": llmhost.estimated_cost,
        }

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the LLMHost into a manifest, with its status.

        :returns: The manifest, or None if there is no such LLMHost.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        llmhost = self.llmhost
        if not llmhost:
            return None
        meta = SAMLLMHostMetadata(
            name=llmhost.name,
            description=llmhost.description,
            version=llmhost.version,
            tags=llmhost.tags_list,
            annotations=llmhost.annotations,
        )
        status = SAMLLMHostStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=llmhost.record_locator,
            created=required(llmhost.created_at, "llmhost.created_at"),
            modified=required(llmhost.updated_at, "llmhost.updated_at"),
            **self.status_for(llmhost),
        )
        model = SAMLLMHost(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=self.service.spec_of(llmhost).model_copy(update={"sharing": llmhost.sharing}),
            status=status,
        )
        return model.model_dump(mode="json", exclude_none=True)

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the class name, for logging."""
        return self.formatted_text(f"{SAMLLMHostBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """Return the manifest kind: LLMHost."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMLLMHost]:
        """Return the LLMHost manifest, as a Pydantic model, from the client's manifest data."""
        if self._manifest:
            if not isinstance(self._manifest, SAMLLMHost):
                raise SAMLLMHostBrokerError("Cached manifest is not a SAMLLMHost instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMLLMHost.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Invalidate the cached LLMHost, and the user's cached LLMHost lists."""
        if self.llmhost:
            LLMHost.get_cached_object(pk=self.llmhost.pk, invalidate=True)
        if self.user_profile:
            LLMHost.get_cached_objects(user_profile=self.user_profile, invalidate=True)
            invalidate_all_cached_llmhosts_for_user_profile(self.user_profile)
        return super().cache_invalidations()

    ORMMetaModelClass = LLMHost
    """The Django ORM model that holds the resource's name and owner: :class:`LLMHost`."""

    @property
    def ORMModelClass(self) -> Type[LLMHost]:
        """Return the Django model of an LLMHost: :class:`~smarter.apps.backoffice.llmhost.models.LLMHost`."""
        return LLMHost

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest: Llama 3.1 8B Instruct, served by vLLM on one A10G GPU.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMLLMHostMetadata(
            name="example_llmhost",
            description="Meta Llama 3.1 8B Instruct, served by vLLM on one NVIDIA A10G GPU, with tool calling.",
            version="1.0.0",
            tags=["example", "llama", "vllm"],
            annotations={"smarter.sh/llmhost/purpose": "example"},
        )
        spec = SAMLLMHostSpec(
            model=SAMLLMHostModel(
                source="huggingface",
                repository="meta-llama/Llama-3.1-8B-Instruct",
                revision="main",
                servedName="llama-3.1-8b-instruct",
                tokenSecret="huggingface_token",
                license="llama3.1",
                architecture="llama",
                parameterCount=8_030_261_248,
                contextWindow=131072,
                quantization="bf16",
                capabilities=SAMLLMHostModelCapabilities(functionCalling=True),
            ),
            compute="gpu_a10g_1x",
            engine=SAMLLMHostEngineConfig(
                name="vllm",
                contextLength=16384,
                gpuMemoryUtilization=0.9,
                args=["--enable-auto-tool-choice", "--tool-call-parser", "llama3_json"],
            ),
            resources=SAMLLMHostResources(gpuCount=1, vramRequiredGb=21, cpu="4", memory="24Gi"),
        )
        status = SAMLLMHostStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMLLMHost(apiVersion=self.api_version, kind=self.kind, metadata=meta_data, spec=spec, status=status)
        return self.json_response_ok(command=command, data=model.model_dump(mode="json", exclude_none=True))

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the LLMHosts that the user may read, by name.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name``, to return one, and an annotation selector.
        :returns: At most :data:`MAX_RESULTS` LLMHosts, with the titles of their columns.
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
        llmhosts = LLMHost.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            llmhosts = llmhosts.filter(name=name)
        llmhosts = self.filter_by_annotation_selector(llmhosts, kwargs)
        items = [
            self.to_camel_case(LLMHostSerializer(llmhost).data) for llmhost in llmhosts.order_by("name")[:MAX_RESULTS]
        ]
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=LLMHostSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the LLMHost from the manifest.

        It doesn't launch, nor relaunch, the LLMHost: ``deploy`` does. An LLMHost that the manifest doesn't change is
        not saved. The tags are set after it is saved, because they are rows of their own.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMLLMHostBrokerError: If the LLMHost can't be saved, or no compute fits it.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        with transaction.atomic():
            llmhost = self.llmhost
            if llmhost is None:
                llmhost = LLMHost(**data)
                changed = True
            else:
                changed = bool(self.assign_changed_fields(llmhost, data))
            changed = changed or self.tags_changed(llmhost, tags)
            try:
                # an unchanged llmhost is not saved again: see assign_changed_fields().
                if changed:
                    llmhost.save()
                    llmhost.tags.set(tags)
            except Exception as e:
                raise SAMLLMHostBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._llmhost = llmhost
        if changed:
            self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: an LLMHost cannot be prompted through its broker.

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
        Return the LLMHost as a manifest, with the status of its last status check.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest. An LLMHost that the user doesn't own is found if it is shared with them.
        :raises SAMBrokerNotReadyError: If the command names no LLMHost.
        :raises SAMBrokerNotFoundError: If there is no such LLMHost that the user may read.
        :raises SAMLLMHostBrokerError: If the LLMHost can't be converted into a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._llmhost = self.readable_by_name(LLMHost, self.llmhost)  # type: ignore[assignment]
        if not self._llmhost:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMLLMHostBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: LLMHost) -> SAMDependents:
        """Return the resources that depend on an LLMHost.

        No other resource refers to an LLMHost.

        :param instance: The LLMHost.
        :returns: An empty list.
        """
        return []

    @staticmethod
    def model_token_secret(llmhost: LLMHost) -> Optional[Secret]:
        """
        Return the Secret of the Hugging Face token that an LLMHost downloads a gated model with.

        :param llmhost: The LLMHost.
        :returns: The Secret that its ``spec.model.tokenSecret`` finds, or None if it names none, or it isn't found.
        """
        spec = llmhost.spec or {}
        model = spec.get("model") or {}
        name = model.get("tokenSecret")
        if not name:
            return None
        try:
            secret = LLMHostService.find_secret(llmhost, name)
        except LLMHostConfigurationError:
            return None
        return secret

    @classmethod
    def references(cls, instance: LLMHost) -> SAMDependents:
        """Return the resources that an LLMHost uses: its LLMHostCompute, and the Secrets of its api key and its model.

        :param instance: The LLMHost.
        :returns: Its LLMHostCompute and Secrets.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmhost.models import LLMHostCompute
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        secret_ids = []
        if instance.api_key_secret is not None:
            secret_ids.append(instance.api_key_secret.pk)
        token_secret = cls.model_token_secret(instance)
        if token_secret is not None:
            secret_ids.append(token_secret.pk)
        return [
            (SAMKinds.LLM_HOST_COMPUTE.value, rows_with_pk(LLMHostCompute.objects, instance.compute_id)),
            (SAMKinds.SECRET.value, Secret.objects.filter(pk__in=secret_ids)),
        ]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the resources that depend on this LLMHost.

        No other resource refers to an LLMHost.

        :returns: An empty list.
        """
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Queue the deletion of the LLMHost: its Kubernetes resources, including its model volume, then the LLMHost.

        The infrastructure worker does it (``delete_llmhost``). The LLMHost is listed, with the message
        :attr:`~smarter.apps.backoffice.llmhost.enum.SAMLLMHostQueuedMessage.DELETE`, until its resources are destroyed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerNotFoundError: If the user owns no such LLMHost.
        :raises SAMBrokerNotReadyError: If the cluster is unavailable.
        :raises SAMLLMHostBrokerError: If the deletion can't be queued.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        llmhost = self.llmhost
        if self.name is None or not llmhost:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmhost.tasks import queue_delete

        try:
            self.cache_invalidations()
            queue_delete(llmhost, service=self.service)
            self._llmhost = None
        except LLMHostServiceError as e:
            self.raise_service_error(e, "delete", command)
        except Exception as e:
            raise SAMLLMHostBrokerError(
                f"Failed to delete {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Check that the LLMHost can be launched on Kubernetes, then queue its launch.

        It returns at once. What can be checked without the cluster's write access is an error now: a budget that
        refuses, an invalid spec, a missing Secret, a cluster that can't be reached. The infrastructure worker launches
        it (``launch_llmhost``). Use ``describe`` to follow the status, which Celery Beat refreshes every few minutes.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: What is known of the LLMHost now.
        :raises SAMBrokerNotFoundError: If the user owns no such LLMHost.
        :raises SAMBrokerNotReadyError: If the cluster is unavailable.
        :raises SAMLLMHostBrokerError: If a check refuses the launch.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        llmhost = self.llmhost
        if self.name is None or not llmhost:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmhost.tasks import queue_launch

        try:
            observation = queue_launch(llmhost, service=self.service)
        except LLMHostServiceError as e:
            self.raise_service_error(e, "deploy", command)
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=observation.to_dict())

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Queue the destruction of the LLMHost's Kubernetes resources.

        Its model volume is kept, unless ``storage.retain`` is false. The infrastructure worker does it
        (``destroy_llmhost``).

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMHost's status, and its status message.
        :raises SAMBrokerNotFoundError: If the user owns no such LLMHost.
        :raises SAMBrokerNotReadyError: If the cluster is unavailable.
        :raises SAMLLMHostBrokerError: If the service refuses for another reason.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        llmhost = self.llmhost
        if self.name is None or not llmhost:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmhost.tasks import queue_destroy

        try:
            queue_destroy(llmhost, service=self.service)
        except LLMHostServiceError as e:
            self.raise_service_error(e, "undeploy", command)
        self.cache_invalidations()
        return self.json_response_ok(
            command=command, data={"status": llmhost.status, "message": llmhost.status_message}
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the most recent log lines of the LLMHost's inference server.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The log lines.
        :raises SAMBrokerNotFoundError: If the user owns no such LLMHost.
        :raises SAMBrokerNotReadyError: If the cluster is unavailable.
        :raises SAMLLMHostBrokerError: If the service refuses for another reason.
        """
        command = SmarterJournalCliCommands(self.logs.__name__)
        llmhost = self.llmhost
        if self.name is None or not llmhost:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            logs = self.service.logs(llmhost)
        except LLMHostServiceError as e:
            self.raise_service_error(e, "get the logs of", command)
        return self.json_response_logs(logs)

    def raise_service_error(self, e: LLMHostServiceError, action: str, command: SmarterJournalCliCommands) -> NoReturn:
        """
        Raise the broker error for an error of the LLMHost service layer, so that the cli answers as the REST api does.

        Call it in the ``except`` block that caught the service's error.
        :func:`smarter.apps.backoffice.api.v1.cli.views.base.http_status_for_exception` maps the broker error to the
        response's status:

        - An error in :data:`~smarter.apps.backoffice.llmhost.services.exceptions.LLMHOST_UNAVAILABLE_ERRORS`, e.g. the
          Kubernetes cluster is unavailable: a dependency that is down, so a 503, which a client may retry later.
        - Any other service error, e.g. an invalid spec or a budget that refuses: the request's, so a 400. It
          is raised without a cause, which the mapping reads as the client's error. The service's error is
          still its context, in the traceback, and its message is in the broker error's.

        :param e: The service layer's error.
        :param action: What failed, e.g. ``deploy`` or ``get the logs of``.
        :param command: The cli command.
        :raises SAMBrokerNotReadyError: if a dependency is unavailable.
        :raises SAMLLMHostBrokerError: otherwise.
        """
        message = f"Failed to {action} {self.kind} {self.name}: {e}"
        if isinstance(e, LLMHOST_UNAVAILABLE_ERRORS):
            raise SAMBrokerNotReadyError(message, thing=self.kind, command=command) from e
        # pylint: disable=raise-missing-from
        raise SAMLLMHostBrokerError(message, thing=self.kind, command=command)


__all__ = ["SAMLLMHostBroker", "SAMLLMHostBrokerError", "spec_to_django_orm"]
