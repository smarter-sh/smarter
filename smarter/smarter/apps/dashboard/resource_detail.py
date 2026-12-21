"""
The detail of one Smarter resource, for the web console's resource lists.

Each list of the web console (see :class:`smarter.lib.django.listview.SmarterListApiView`) opens a resource's
detail when one of its rows is chosen. Besides the row's own fields, the detail shows:

- **its manifest**, as YAML, as ``smarter describe`` returns it;
- **its hierarchy**: the tree of every resource that it uses, recursively
  (:meth:`~smarter.lib.manifest.broker.AbstractBroker.dependency_tree`);
- **its dependents**: the resources that use it, and that keep it from being deleted
  (:meth:`~smarter.lib.manifest.broker.AbstractBroker.dependents`).

A resource is identified by its SAM kind and its record locator, e.g. ``Guardrail`` and ``guardrail-rMTAwx``.
Each row of a list has the url of its detail, its ``detail_url``, which
:class:`smarter.apps.account.serializers.MetaDataWithOwnershipModelSerializer` adds.
"""

from typing import Optional

import yaml
from django.db import models
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from smarter.apps.account.models import UserProfile
from smarter.apps.api.v1.cli.brokers import Brokers
from smarter.lib import json, logging
from smarter.lib.django.listview import ListviewPageRequest
from smarter.lib.manifest.broker import AbstractBroker, SAMDependents
from smarter.lib.manifest.models import SAMDependencyTreeNode
from smarter.lib.manifest.record_locator import (
    console_url,
    models_by_record_locator_prefix,
    parse_record_locator,
    record_locator_prefix,
)
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class ResourceDetail(BaseModel):
    """The detail of one resource: its manifest, the resources that it uses, and those that use it."""

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    kind: str = Field(..., description="The resource's SAM kind, e.g. Guardrail.")
    name: Optional[str] = Field(default=None, description="The resource's name.")
    record_locator: str = Field(..., description="The resource's record locator, e.g. guardrail-rMTAwx.")
    url: Optional[str] = Field(
        default=None, description="The resource's manifest page in the web console, where its manifest can be edited."
    )
    manifest: Optional[str] = Field(default=None, description="The resource's manifest, as YAML, or None on error.")
    manifest_error: str = Field(default="", description="Why the manifest could not be read, or an empty string.")
    tree: SAMDependencyTreeNode = Field(..., description="The resource, and every resource that it uses, recursively.")
    dependents: list[SAMDependencyTreeNode] = Field(
        default_factory=list,
        description=(
            "The resources that use this one, without their own children. One that the user may not read "
            "is locked: it has its kind and record locator only."
        ),
    )


def resource_detail_url(kind: Optional[str], record_locator: Optional[str]) -> Optional[str]:
    """
    Return the url of a resource's detail, from its kind and record locator.

    The list api serializers (:class:`smarter.apps.account.serializers.MetaDataWithOwnershipModelSerializer`) and
    the REST api's contract models send it as ``detailUrl``.

    .. code-block:: python

        resource_detail_url("Guardrail", "guardrail-rMTAwx")
        # '/api/web/dashboard/resource/Guardrail/guardrail-rMTAwx/'

    :param kind: The resource's SAM kind, e.g. ``Guardrail``.
    :type kind: Optional[str]
    :param record_locator: The resource's record locator.
    :type record_locator: Optional[str]
    :returns: The url, or None if either is missing.
    :rtype: Optional[str]
    """
    # the dashboard's urls import views that import the serializers. pylint: disable=import-outside-toplevel
    from django.conf import settings

    from smarter.apps.dashboard.views.views.api.urls import DashboardApiReverseNames
    from smarter.lib.django.shortcuts import reverse

    if not kind or not record_locator:
        return None
    return reverse(
        f"{DashboardApiReverseNames.namespace}:{DashboardApiReverseNames.resource_detail}",
        kwargs={"kind": str(kind), "record_locator": record_locator},
        urlconf=settings.ROOT_URLCONF,
    )


KIND_BY_RECORD_LOCATOR_PREFIX: dict[str, str] = {
    "apiconnection": "ApiConnection",
    "budget": "Budget",
    "catalog": "Catalog",
    "customdomain": "CustomDomain",
    "guardrail": "Guardrail",
    "interview": "Interview",
    "llmclient": "LLMClient",
    "llmhost": "LLMHost",
    "llmhostcompute": "LLMHostCompute",
    "mcpclient": "MCPClient",
    "orchestrator": "Orchestrator",
    "provider": "Provider",
    "proxy": "Proxy",
    "secret": "Secret",
    "smarterauthtoken": "SmarterAuthToken",
    "sqlconnection": "SqlConnection",
    "vectorsearch": "Vectorsearch",
    "vectorstoremeta": "Vectorstore",
}
"""
The SAM kind of the resources of each record locator prefix that has a manifest page.

A plugin's kind is its own ``kind`` field, so its prefix isn't here. A test checks the map against
:func:`smarter.lib.manifest.record_locator.console_paths`.
"""


def kind_of_instance(instance: models.Model) -> Optional[str]:
    """
    Return a resource's SAM kind: its own ``kind`` field, as a plugin has, or its model's.

    :param instance: The resource's Django ORM instance.
    :type instance: models.Model
    :returns: The kind, e.g. ``Guardrail``, or None for a model that has no manifest page.
    :rtype: Optional[str]
    """
    own_kind = getattr(instance, "kind", None)
    own_kind = getattr(own_kind, "value", own_kind)
    if isinstance(own_kind, str) and own_kind:
        return own_kind
    return KIND_BY_RECORD_LOCATOR_PREFIX.get(record_locator_prefix(type(instance)))


def model_has_kind(model: type[models.Model]) -> bool:
    """
    Return whether a model's rows are SAM resources, which have a kind, a broker and a manifest.

    A model's rows have a kind when its record locator prefix is in :data:`KIND_BY_RECORD_LOCATOR_PREFIX`, or when
    each row has its own ``kind``, a field or a property, as a plugin's PluginMeta has (see :func:`kind_of_instance`).

    :param model: The Django model.
    :type model: type[models.Model]
    :returns: True if its rows have a kind.
    :rtype: bool
    """
    prefix = record_locator_prefix(model)
    if prefix in KIND_BY_RECORD_LOCATOR_PREFIX:
        return True
    return hasattr(model, "kind")


def readable_instance(user, record_locator: str) -> Optional[models.Model]:
    """
    Return the resource of a record locator, if the user may read it.

    :param user: The authenticated user.
    :param record_locator: The resource's record locator, e.g. ``guardrail-rMTAwx``.
    :type record_locator: str
    :returns: The resource's Django ORM instance, or None if there is none, or the user may not read it: the model's
        manager's ``with_read_permission_for()`` decides, or the instance's ``is_readable_by()``; a model with
        neither is read by nobody.
    :rtype: Optional[models.Model]
    """
    try:
        prefix, _ = parse_record_locator(record_locator)
    except ValueError:
        return None
    model = models_by_record_locator_prefix().get(prefix)
    if model is None:
        return None
    instance = model.get_object_by_locator(record_locator)  # type: ignore[attr-defined]
    if instance is None:
        return None
    # a model's read rule: its manager's, for an owned resource, or its own, e.g. a Budget's. A model that has
    # neither is read by nobody, so that a model without a rule never leaks through the api.
    manager = type(instance)._default_manager  # pylint: disable=protected-access
    if hasattr(manager, "with_read_permission_for"):
        if not manager.filter(pk=instance.pk).with_read_permission_for(user).exists():  # type: ignore[attr-defined]
            return None
        return instance
    is_readable_by = getattr(instance, "is_readable_by", None)
    if callable(is_readable_by) and is_readable_by(user):
        return instance
    return None


def instance_of_kind(broker, kind: str, instance: models.Model) -> Optional[models.Model]:
    """
    Return a resource as a row of a kind's model, or None if it is not of the kind.

    The kind and the record locator of a detail's url are separate, so a url could pair a resource with
    another kind, whose broker would then find a different resource by the same name. A resource of the kind
    is a row of its broker's model, or of its meta model (a plugin's PluginMeta). A row of a parent model of
    the kind's model, e.g. the ConnectionBase of an SqlConnection, which a list may show, is the kind's row of
    the same primary key, if it has one.

    :param broker: A broker of the kind.
    :type broker: AbstractBroker
    :param kind: The SAM kind, e.g. ``Guardrail``.
    :type kind: str
    :param instance: The resource's Django ORM instance.
    :type instance: models.Model
    :returns: The resource's row of the kind's model, or None.
    :rtype: Optional[models.Model]
    """
    own_kind = getattr(instance, "kind", None)
    own_kind = getattr(own_kind, "value", own_kind)
    if isinstance(own_kind, str) and own_kind and Brokers.get_broker(own_kind) is not Brokers.get_broker(kind):
        return None
    model_classes: list[type[models.Model]] = []
    for attribute in ("ORMMetaModelClass", "ORMModelClass"):
        try:
            model_class = getattr(broker, attribute)
        # a broker that doesn't implement one of them. pylint: disable=W0718
        except Exception:
            continue
        if isinstance(model_class, type) and issubclass(model_class, models.Model):
            model_classes.append(model_class)
    for model_class in model_classes:
        if isinstance(instance, model_class):
            return instance
    for model_class in model_classes:
        if issubclass(model_class, type(instance)):
            return model_class._default_manager.filter(pk=instance.pk).first()  # pylint: disable=protected-access
    return None


def owner_broker(
    kind: str, instance: models.Model, reader=None
) -> tuple[Optional[AbstractBroker], Optional[ListviewPageRequest], str]:
    """
    Return a broker of a resource, on behalf of its owner, in its own account, and the request it was built with.

    A broker finds a resource by its name among those of its own user profile, so it is built for the resource's
    owner. A resource that has no owner, e.g. a Budget, gets a broker for the user who reads it. The caller has
    already checked that the user may read it (see :func:`readable_instance`).

    :param kind: The resource's SAM kind.
    :type kind: str
    :param instance: The resource's Django ORM instance, which has a ``name``, and usually a ``user_profile``.
    :type instance: models.Model
    :param reader: The user who reads it, for a resource that has no owner.
    :returns: The broker and its request, and an empty string, or None, None and why there is no broker.
    :rtype: tuple[Optional[AbstractBroker], Optional[ListviewPageRequest], str]
    :raises Exception: Whatever the broker raises when the resource's stored data doesn't initialize it.
    """
    broker_class = Brokers.get_broker(kind)
    owner_profile = getattr(instance, "user_profile", None)
    owner = getattr(owner_profile, "user", None)
    if owner is None and not hasattr(instance, "user_profile"):
        owner = reader
    name = getattr(instance, "name", None)
    if broker_class is None or owner is None or not name:
        return None, None, f"A {kind} has no manifest."
    request = ListviewPageRequest(owner)
    # the owner's profile in the resource's own account: the owner's default profile may be another account's, e.g.
    # the newest account that they joined, where the broker wouldn't find the resource.
    broker_kwargs: SmarterDictType = {"name": name, "kind": kind}
    if isinstance(owner_profile, UserProfile):
        broker_kwargs["user_profile"] = owner_profile
    broker = broker_class(request, **broker_kwargs)
    return broker, request, ""


def dependent_names(kind: str, instance: models.Model, reader) -> list[str]:
    """
    Return the resources that depend on a resource, and keep it from being deleted, as the reader may see them.

    These are the resources that the broker's ``verify_no_dependencies()`` names when it refuses a delete. A
    superuser sees each one's kind and name. Another user sees those of their own account, and a count of the
    others, as ``smarter delete`` tells them.

    :param kind: The resource's SAM kind.
    :type kind: str
    :param instance: The resource's Django ORM instance.
    :type instance: models.Model
    :param reader: The user who would delete it.
    :returns: A line for each dependent, e.g. ``LLMClient stackademy``, sorted, or an empty list if there are none,
        or the resource has no broker.
    :rtype: list[str]
    """
    try:
        broker, _, _ = owner_broker(kind, instance, reader=reader)
        if broker is None:
            return []
        references = broker.dependency_references()
    # a resource whose broker doesn't initialize has no dependents that its broker could find. pylint: disable=W0718
    except Exception as e:
        logger.warning("could not list the dependents of %s %s: %s", kind, getattr(instance, "name", None), e)
        return []
    reader_profile = UserProfile.get_cached_object(user=reader) if reader is not None else None
    reader_account = getattr(reader_profile, "account", None)
    is_superuser = getattr(reader, "is_superuser", False)
    names: list[str] = []
    hidden = 0
    for reference in references:
        same_account = reader_account is not None and reference.account == reader_account
        if is_superuser or same_account:
            names.append(f"{reference.kind} {reference.name}")
        else:
            hidden += 1
    names.sort()
    if hidden:
        names.append(f"{hidden} resource(s) in other accounts")
    return names


def delete_with_broker(kind: str, instance: models.Model, reader) -> str:
    """
    Delete a resource with its broker, as ``smarter delete`` does.

    The broker refuses while other resources depend on it, invalidates its caches, and journals the delete.

    :param kind: The resource's SAM kind.
    :type kind: str
    :param instance: The resource's Django ORM instance.
    :type instance: models.Model
    :param reader: The user who deletes it, for a resource that has no owner.
    :returns: An empty string if it was deleted, or why it wasn't.
    :rtype: str
    """
    name = getattr(instance, "name", None)
    try:
        broker, request, error = owner_broker(kind, instance, reader=reader)
        if broker is None or request is None:
            return error
        broker.delete(request)
    # the broker's refusal, e.g. SAMBrokerDependenciesError, or any failure of the delete. pylint: disable=W0718
    except Exception as e:
        logger.warning("could not delete %s %s: %s", kind, name, e)
        return str(e)
    logger.info("deleted %s %s", kind, name)
    return ""


def manifest_data(kind: str, instance: models.Model, reader=None) -> tuple[Optional[SmarterDictType], str]:
    """
    Return a resource's manifest, as ``smarter describe`` returns it to its owner.

    The resource is described by :func:`owner_broker`, on behalf of its owner. The caller has already checked that the
    user may read it (see :func:`readable_instance`).

    :param kind: The resource's SAM kind.
    :type kind: str
    :param instance: The resource's Django ORM instance, which has a ``name``, and usually a ``user_profile``.
    :type instance: models.Model
    :param reader: The user who reads it, for a resource that has no owner.
    :returns: The manifest, and an empty string, or None and why it could not be read.
    :rtype: tuple[Optional[SmarterDictType], str]
    """
    name = getattr(instance, "name", None)
    try:
        broker, request, error = owner_broker(kind, instance, reader=reader)
        if broker is None or request is None:
            return None, error
        response = broker.describe(request)
        data = json.loads(response.content).get("data")
    # a broken resource must not break its detail: its other tabs still work. pylint: disable=W0718
    except Exception as e:
        logger.warning("could not describe %s %s: %s", kind, name, e)
        return None, str(e)
    if not isinstance(data, dict):
        return None, f"The {kind} {name} has no manifest."
    return data, ""


def manifest_to_yaml(data: SmarterDictType) -> str:
    """
    Return a manifest as YAML, in the order of its fields, as ``smarter describe`` prints it.

    :param data: The manifest.
    :type data: SmarterDictType
    :returns: The YAML.
    :rtype: str
    """
    return yaml.safe_dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)


def manifest_yaml(kind: str, instance: models.Model, reader=None) -> tuple[Optional[str], str]:
    """
    Return a resource's manifest, as YAML, as ``smarter describe`` returns it to its owner.

    See :func:`manifest_data`.

    :param kind: The resource's SAM kind.
    :type kind: str
    :param instance: The resource's Django ORM instance, which has a ``name``, and usually a ``user_profile``.
    :type instance: models.Model
    :param reader: The user who reads it, for a resource that has no owner.
    :returns: The manifest, and an empty string, or None and why it could not be read.
    :rtype: tuple[Optional[str], str]
    """
    data, error = manifest_data(kind, instance, reader=reader)
    if data is None:
        return None, error
    return manifest_to_yaml(data), ""


def row_kind(kind: Optional[str], row: models.Model) -> str:
    """
    Return the SAM kind of a row of a broker's ``dependents()`` or ``references()``.

    :param kind: The kind that the broker gives with the rows, or None if each row has its own, as a plugin's does.
    :type kind: Optional[str]
    :param row: The row.
    :type row: models.Model
    :returns: The kind, e.g. ``SqlPlugin``.
    :rtype: str
    """
    if kind:
        return kind
    own_kind = row.kind  # type: ignore[attr-defined]
    return str(getattr(own_kind, "value", own_kind))


def nodes_of_rows(broker: AbstractBroker, groups: SAMDependents) -> list[SAMDependencyTreeNode]:
    """
    Return a node for each row of a broker's ``dependents()`` or ``references()``, without its own children.

    :param broker: A broker of the reader's request, so that what they may not read is locked.
    :type broker: AbstractBroker
    :param groups: The kinds and rows.
    :type groups: SAMDependents
    :returns: A node for each row, once.
    :rtype: list[SAMDependencyTreeNode]
    """
    nodes: list[SAMDependencyTreeNode] = []
    for kind, rows in groups:
        unique = {row.pk: row for row in rows}
        for row in unique.values():
            node = broker.dependency_tree_node(row_kind(kind, row), row, ancestors=frozenset(), recursive=False)
            nodes.append(node)
    return nodes


def resource_detail(request, kind: Optional[str], record_locator: str) -> Optional[ResourceDetail]:
    """
    Return the detail of a resource that the request's user may read.

    The hierarchy and the dependents are built by a broker of the user's own request, so that a resource that
    the user may not read is locked in them, as in the Prompt Engineer's Workbench's Architecture tab.

    .. code-block:: python

        detail = resource_detail(request, "Guardrail", "guardrail-rMTAwx")
        detail.model_dump(mode="json")
        # {"kind": "Guardrail", "name": "pii_redaction", "recordLocator": "guardrail-rMTAwx",
        #  "url": "/guardrail/guardrails/rMTAwx/", "manifest": "apiVersion: smarter.sh/v1\\n...",
        #  "manifestError": "", "tree": {...}, "dependents": [{"kind": "LLMClient", ...}]}

    :param request: The request, whose user is authenticated.
    :param kind: The resource's SAM kind, e.g. ``Guardrail``, or None for the kind of the record locator's resource,
        as a manifest page, which knows only the record locator, asks: see :func:`kind_of_instance`.
    :type kind: Optional[str]
    :param record_locator: The resource's record locator.
    :type record_locator: str
    :returns: The detail, or None if there is no such resource, the user may not read it, or no broker
        knows its kind.
    :rtype: Optional[ResourceDetail]
    """
    instance = readable_instance(request.user, record_locator)
    if instance is not None and not kind:
        kind = kind_of_instance(instance)
    broker_class = Brokers.get_broker(kind) if kind else None
    if broker_class is None or instance is None or not kind:
        logger.debug("no %s %s for %s", kind, record_locator, request.user)
        return None
    name = getattr(instance, "name", None)
    broker = broker_class(request, name=name, kind=kind)
    instance = instance_of_kind(broker, kind, instance)
    if instance is None:
        logger.warning("%s is not a %s", record_locator, kind)
        return None
    record_locator = getattr(instance, "record_locator", record_locator)
    tree = broker.dependency_tree_node(kind, instance, ancestors=frozenset())
    dependents = nodes_of_rows(broker, broker_class.dependents(instance))
    manifest, manifest_error = manifest_yaml(kind, instance, reader=request.user)
    return ResourceDetail(
        kind=kind,
        name=name,
        record_locator=record_locator,
        url=console_url(record_locator),
        manifest=manifest,
        manifest_error=manifest_error,
        tree=tree,
        dependents=sorted(dependents, key=lambda node: (node.kind, node.name or "")),
    )
