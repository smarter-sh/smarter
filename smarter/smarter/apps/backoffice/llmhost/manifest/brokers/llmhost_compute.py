# pylint: disable=W0718,R0904
"""
The broker of LLMHostCompute manifests, which carries out the cli's commands for the kind.

- ``apply``: create or update the LLMHostCompute from its manifest. It does not create the node group: an LLMHost's
  launch does, when it first needs one of its nodes. While the node group exists, only ``nodeGroup.maxNodes`` and
  ``cost`` can change, because a node group's nodes cannot be changed in place.
- ``deploy``: reconcile the node group with its LLMHosts: create it, if they need nodes, add the nodes that they need,
  and remove those that they do not.
- ``describe``: the manifest, with the node group's status as of its last reconcile.
- ``get``: the LLMHostComputes that the user may read, including the built-in ones.
- ``delete``: delete the LLMHostCompute and its node group. Refused while LLMHosts use it.
"""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.db.models import ProtectedError
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.llmhost.manifest.models.llmhost_compute.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost_compute.metadata import (
    SAMLLMHostComputeMetadata,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost_compute.model import (
    SAMLLMHostCompute,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost_compute.spec import (
    SAMLLMHostComputeCost,
    SAMLLMHostComputeGpu,
    SAMLLMHostComputeNode,
    SAMLLMHostComputeNodeGroup,
    SAMLLMHostComputeSpec,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost_compute.status import (
    SAMLLMHostComputeStatus,
)
from smarter.apps.backoffice.llmhost.models import LLMHostCompute
from smarter.apps.backoffice.llmhost.models.compute import LLMHostComputeNodeGroupStatus
from smarter.apps.backoffice.llmhost.serializers import LLMHostComputeSerializer
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.account.caching import smarter_cached_objects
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
    __name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The most LLMHostComputes that the ``get`` command returns."""


def compute_spec_to_django_orm(spec: SAMLLMHostComputeSpec) -> SmarterDictType:
    """
    Return the LLMHostCompute fields of a spec: the spec, and copies of what sizing and node groups use.

    :param spec: The spec.
    :returns: The model's fields, by name.
    """
    node = spec.node
    gpu = node.gpu
    return {
        # sharing is a field of its own.
        "spec": spec.model_dump(mode="json", exclude_none=True, exclude={"sharing"}),
        "instance_type": node.instanceType,
        "cpu": node.cpu,
        "memory_gb": node.memoryGb,
        "gpu_type": gpu.type if gpu else "",
        "gpu_count": gpu.count if gpu else 0,
        "gpu_memory_gb": gpu.memoryGb if gpu else 0,
        "max_nodes": spec.nodeGroup.maxNodes,
        "price_per_hour": spec.cost.perHour,
    }


def immutable_changes(compute: LLMHostCompute, spec: SAMLLMHostComputeSpec) -> list[str]:
    """
    Return the parts of the spec that changed, and that an existing node group cannot change: its nodes, and subnets.

    :param compute: The LLMHostCompute, with its stored spec.
    :param spec: The spec being applied.
    :returns: The changed paths, e.g. ``["node", "nodeGroup.subnetIds"]``, or an empty list.
    """
    old = compute.spec or {}
    new = spec.model_dump(mode="json", exclude_none=True)
    changes = []
    if old.get("node") != new.get("node"):
        changes.append("node")
    old_nodegroup = old.get("nodeGroup", {}) or {}
    old_subnet_ids = old_nodegroup.get("subnetIds", [])
    new_subnet_ids = new["nodeGroup"].get("subnetIds", [])
    if old_subnet_ids != new_subnet_ids:
        changes.append("nodeGroup.subnetIds")
    return changes


class SAMLLMHostComputeBrokerError(SAMBrokerError):
    """Base exception for Smarter API LLMHostCompute Broker handling."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter API LLMHostCompute Manifest Broker Error"


class SAMLLMHostComputeBroker(AbstractBroker[LLMHostCompute, LLMHostCompute]):
    """
    Broker for :py:class:`SAM <smarter.apps.core.manifest.models.AbstractSAMMetadataBase>` LLMHostCompute manifests.

    It converts between LLMHostCompute manifests and the
    :class:`~smarter.apps.backoffice.llmhost.models.LLMHostCompute` Django ORM model. The node group is the
    infrastructure worker's: ``deploy`` queues its reconcile, and deleting the compute queues its
    deletion (:mod:`smarter.apps.backoffice.llmhost.tasks`).
    """

    _manifest: Optional[SAMLLMHostCompute] = None
    _pydantic_model: Type[SAMLLMHostCompute] = SAMLLMHostCompute
    deployable = True
    _compute: Optional[LLMHostCompute] = None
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
        """Return the Django ORM model serializer class for the LLMHostCompute."""
        return LLMHostComputeSerializer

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
    def compute(self) -> Optional[LLMHostCompute]:
        """
        Return the user's LLMHostCompute with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._compute:
            return self._compute
        if not self.user_profile or not self.name:
            return None
        self._compute = LLMHostCompute.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._compute

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the fields of an LLMHostCompute.

        :returns: The model's fields, by name.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        return {**super().manifest_to_django_orm(), **compute_spec_to_django_orm(self.manifest.spec)}

    @staticmethod
    def status_for(compute: LLMHostCompute) -> SmarterDictType:
        """
        Return the node group's state, as of its last reconcile.

        :param compute: The LLMHostCompute.
        :returns: The fields of the manifest's ``status``.
        """
        return {
            "nodeGroupName": compute.nodegroup_name,
            "nodeGroupStatus": compute.nodegroup_status,
            "desiredNodes": compute.desired_nodes,
            "readyNodes": compute.ready_nodes,
            "llmhosts": compute.llmhosts.count(),  # type: ignore[attr-defined]
            "message": compute.status_message or None,
            "lastReconciledAt": compute.last_reconciled_at,
        }

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the LLMHostCompute into a manifest, with its status.

        :returns: The manifest, or None if there is no such LLMHostCompute.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        compute = self.compute
        if not compute:
            return None
        meta = SAMLLMHostComputeMetadata(
            name=compute.name,
            description=compute.description,
            version=compute.version,
            tags=compute.tags_list,
            annotations=compute.annotations,
        )
        status = SAMLLMHostComputeStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=compute.record_locator,
            created=required(compute.created_at, "compute.created_at"),
            modified=required(compute.updated_at, "compute.updated_at"),
            **self.status_for(compute),
        )
        model = SAMLLMHostCompute(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=SAMLLMHostComputeSpec(**{**(compute.spec or {}), "sharing": compute.sharing}),
            status=status,
        )
        return model.model_dump(mode="json", exclude_none=True)

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the class name, for logging."""
        return self.formatted_text(f"{SAMLLMHostComputeBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """Return the manifest kind: LLMHostCompute."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMLLMHostCompute]:
        """Return the LLMHostCompute manifest, as a Pydantic model, from the client's manifest data."""
        if self._manifest:
            if not isinstance(self._manifest, SAMLLMHostCompute):
                raise SAMLLMHostComputeBrokerError(
                    "Cached manifest is not a SAMLLMHostCompute instance", thing=self.kind
                )
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMLLMHostCompute.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Invalidate the cached LLMHostCompute, and the user's cached LLMHostCompute lists."""
        if self.compute:
            LLMHostCompute.get_cached_object(pk=self.compute.pk, invalidate=True)
        if self.user_profile:
            LLMHostCompute.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    ORMMetaModelClass = LLMHostCompute
    """The Django ORM model that holds the resource's name and owner: :class:`LLMHostCompute`."""

    @property
    def ORMModelClass(self) -> Type[LLMHostCompute]:
        """Return the Django model of an LLMHostCompute: :class:`~smarter.apps.backoffice.llmhost.models.LLMHostCompute`."""
        return LLMHostCompute

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest: g6.2xlarge nodes with one NVIDIA L4.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMLLMHostComputeMetadata(
            name="example_gpu_l4_1x",
            description="One NVIDIA L4 with 24 GB, 8 vCPUs and 32 GiB.",
            version="1.0.0",
            tags=["example", "gpu", "l4"],
            annotations={"smarter.sh/llmhostcompute/purpose": "example"},
        )
        spec = SAMLLMHostComputeSpec(
            node=SAMLLMHostComputeNode(
                instanceType="g6.2xlarge",
                cpu=8,
                memoryGb=32,
                gpu=SAMLLMHostComputeGpu(type="L4", count=1, memoryGb=24),
                diskSizeGb=100,
            ),
            nodeGroup=SAMLLMHostComputeNodeGroup(maxNodes=4),
            cost=SAMLLMHostComputeCost(perHour="0.9776"),  # type: ignore[arg-type]
        )
        status = SAMLLMHostComputeStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMLLMHostCompute(
            apiVersion=self.api_version, kind=self.kind, metadata=meta_data, spec=spec, status=status
        )
        return self.json_response_ok(command=command, data=model.model_dump(mode="json", exclude_none=True))

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the LLMHostComputes that the user may read, by name.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name``, to return one, and an annotation selector.
        :returns: At most :data:`MAX_RESULTS` LLMHostComputes, with the titles of their columns.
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
        computes = LLMHostCompute.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            computes = computes.filter(name=name)
        computes = self.filter_by_annotation_selector(computes, kwargs)
        items = [
            self.to_camel_case(LLMHostComputeSerializer(compute).data)
            for compute in computes.order_by("name")[:MAX_RESULTS]
        ]
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=LLMHostComputeSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the LLMHostCompute from the manifest.

        It does not create the node group. The tags are set after the LLMHostCompute is saved, because they are rows of
        their own.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMLLMHostComputeBrokerError: If the manifest changes what an existing node group can't change, or the
            LLMHostCompute can't be saved.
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
            compute = self.compute
            if compute is None:
                compute = LLMHostCompute(**data)
            else:
                changes = immutable_changes(compute, self.manifest.spec)
                if changes and compute.nodegroup_status != LLMHostComputeNodeGroupStatus.ABSENT:
                    raise SAMLLMHostComputeBrokerError(
                        f"Failed to apply {self.kind} {self.name}: its node group {compute.nodegroup_name} exists, "
                        f"so {', '.join(changes)} cannot change. Apply a new {self.kind} instead.",
                        thing=self.kind,
                        command=command,
                    )
                for key, value in data.items():
                    setattr(compute, key, value)
            try:
                compute.save()
                compute.tags.set(tags)
            except Exception as e:
                raise SAMLLMHostComputeBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._compute = compute
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: an LLMHostCompute cannot be prompted through its broker.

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
        Return the LLMHostCompute as a manifest, with the node group's status as of its last reconcile.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest. An LLMHostCompute that the user doesn't own is found if it is shared with them.
        :raises SAMBrokerNotReadyError: If the command names no LLMHostCompute.
        :raises SAMBrokerNotFoundError: If there is no such LLMHostCompute that the user may read.
        :raises SAMLLMHostComputeBrokerError: If it can't be converted into a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._compute = self.readable_by_name(LLMHostCompute, self.compute)  # type: ignore[assignment]
        if not self._compute:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMLLMHostComputeBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: LLMHostCompute) -> SAMDependents:
        """Return the LLMHosts that run on an LLMHostCompute.

        :param instance: The LLMHostCompute.
        :returns: The LLMHosts whose ``spec.compute`` is the LLMHostCompute.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        return [(SAMKinds.LLM_HOST.value, instance.llmhosts.all())]  # type: ignore[attr-defined]

    @classmethod
    def references(cls, instance: LLMHostCompute) -> SAMDependents:
        """Return the resources that an LLMHostCompute uses: none.

        :param instance: The LLMHostCompute.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the LLMHosts that run on this LLMHostCompute.

        :returns: A broker for each LLMHost whose ``spec.compute`` is this LLMHostCompute.
        """
        return self.dependency_brokers_for(self.compute)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the LLMHostCompute, unless LLMHosts use it, and queue the deletion of its node group.

        The infrastructure worker deletes the node group (``delete_llmhost_nodegroup``).

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerNotFoundError: If the user owns no such LLMHostCompute.
        :raises SAMLLMHostComputeBrokerError: If the LLMHostCompute can't be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        compute = self.compute
        if self.name is None or not compute:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            # the pre_delete receiver queues the deletion of the node group.
            compute.delete()
            self._compute = None
        except (ProtectedError, Exception) as e:
            raise SAMLLMHostComputeBrokerError(
                f"Failed to delete {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Queue the reconcile of the node group with its LLMHosts: create it, and add or remove nodes, as they need.

        The infrastructure worker does it (``reconcile_llmhost_compute``), and checks again every 30 seconds until the
        node group is settled. It returns at once: follow it with ``describe``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The compute's stored state.
        :raises SAMBrokerNotFoundError: If the user owns no such LLMHostCompute.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        compute = self.compute
        if self.name is None or not compute:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmhost.tasks import queue_reconcile

        queue_reconcile(compute)
        self.cache_invalidations()
        data = {
            "compute": compute.name,
            "nodegroup_status": compute.nodegroup_status,
            "desired": compute.desired_nodes,
            "ready": compute.ready_nodes,
            "message": compute.status_message,
        }
        return self.json_response_ok(command=command, data=data)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: undeploy the LLMHosts instead, and the idle nodes are removed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"Undeploy not implemented: undeploy the {self.kind}'s LLMHosts, and its idle nodes are removed.",
            thing=self.kind,
            command=command,
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``logs`` command: an LLMHostCompute has no logs.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(message="Logs not implemented", thing=self.kind, command=command)


__all__ = [
    "SAMLLMHostComputeBroker",
    "SAMLLMHostComputeBrokerError",
    "compute_spec_to_django_orm",
    "immutable_changes",
]
