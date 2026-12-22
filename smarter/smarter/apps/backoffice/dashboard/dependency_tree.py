"""
The dependency tree of a Smarter resource: the resource, and, recursively, every resource that it uses.

The web console draws it with a card for each resource, in a resource's detail dialog
(:mod:`smarter.apps.backoffice.dashboard.resource_detail`), in the diagrams of the dashboard, and in an LLMClient's
Architecture tab. Each kind's broker says which resources a resource uses, with its
:meth:`~smarter.lib.manifest.broker.AbstractBroker.references`, and which row is the resource, with its
:attr:`~smarter.lib.manifest.broker.AbstractBroker.dependency_tree_instance`. This module follows them.

.. code-block:: python

    broker = SAMLLMClientBroker(request=request, name="stackademy_sql", kind="LLMClient")
    tree = dependency_tree(broker)
    tree.model_dump(mode="json")
    # {"kind": "LLMClient", "icon": "artificial-intelligence", "name": "stackademy_sql",
    #  "owner": "Ada Lovelace (ada)",
    #  "recordLocator": "llmclient-rMTAwMDAxMwx",
    #  "url": "/workbench/llm-clients/rMTAwMDAxMwx/manifest/", "readable": True,
    #  "children": [{"kind": "SqlPlugin", "name": "stackademy_sql", ...,
    #                "children": [{"kind": "SqlConnection", ..., "children": [{"kind": "Secret", ...}]}]}]}
"""

from collections.abc import Iterable
from typing import TYPE_CHECKING, List, Optional

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import models
from pydantic import ConfigDict, Field

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.dashboard.console_pages import (
    console_url,
    resource_detail_url,
)
from smarter.apps.core.platform.sam.kinds import sam_kind_icon
from smarter.lib.manifest.models import SmarterBasePydanticModel

if TYPE_CHECKING:
    from smarter.lib.manifest.broker import AbstractBroker


class SAMDependencyTreeNode(SmarterBasePydanticModel):
    """
    A resource in a dependency tree: the resource, and, recursively, every resource that it uses.

    It is the opposite direction of :class:`smarter.lib.manifest.models.SAMDependency`, which lists the resources
    that depend on a resource. An LLMClient's tree has its Provider, its plugins, their Connections, and those
    Connections' Secrets. See :func:`smarter.apps.backoffice.dashboard.dependency_tree.dependency_tree`.

    A resource that the user may not read keeps its kind and record locator, so that the tree still
    shows that something is there, but not its name, owner or urls, or what it uses in turn.

    Each readable resource has two urls: ``url``, its manifest page in the web console, where its
    manifest can be edited, and ``detailUrl``, the api of its detail (its manifest, what it uses and
    what uses it), which a resource's detail dialog in the web console shows when its card is chosen.

    Example:

    .. code-block:: json

        {
          "kind": "LLMClient",
          "icon": "artificial-intelligence",
          "name": "stackademy_sql",
          "owner": "Ada Lovelace (ada)",
          "recordLocator": "llmclient-rMTAwMDAxMwx",
          "url": "/workbench/llm-clients/rMTAwMDAxMwx/manifest/",
          "detailUrl": "/api/web/dashboard/resource/LLMClient/llmclient-rMTAwMDAxMwx/",
          "readable": true,
          "children": [
            {
              "kind": "SqlPlugin",
              "icon": "file-sheet",
              "name": "stackademy_sql",
              "owner": "Ada Lovelace (ada)",
              "recordLocator": "pluginmeta-rMTEx",
              "url": "/llm-tools/plugins/rMTEx/",
              "detailUrl": "/api/web/dashboard/resource/SqlPlugin/pluginmeta-rMTEx/",
              "readable": true,
              "children": []
            }
          ]
        }
    """

    # a node always has every field, so its JSON Schema, from which the workbench's Architecture tab
    # generates its TypeScript types, marks the fields that have defaults as required too.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    kind: str = Field(
        ...,
        description="kind[String]: The SAM kind of the resource, e.g. LLMClient. Read only.",
    )

    icon: str = Field(
        ...,
        description=(
            "icon[String]: The kind's icon in the web console, a Keen Icons name without its ki- prefix, e.g. "
            "lock-2 for a Secret. See sam_kind_icon(). Read only."
        ),
    )

    name: Optional[str] = Field(
        default=None,
        description=(
            "name[String]: The name of the resource, or an Extension's slug, e.g. weather. None if the user may not "
            "read it. Read only."
        ),
    )

    owner: Optional[str] = Field(
        default=None,
        description=(
            "owner[String]: Who owns the resource: its owner's full name and username, e.g. Ada Lovelace (ada), "
            "or an Extension's publisher. None if the user may not read it, or if it has no owner. Read only."
        ),
    )

    recordLocator: Optional[str] = Field(
        default=None,
        description=(
            "recordLocator[String]: The resource's record locator, e.g. llmclient-rMTAwMDAxMwx, from which its "
            "web console url is derived. None for a resource that has none, e.g. a User. Read only."
        ),
    )

    url: Optional[str] = Field(
        default=None,
        description=(
            "url[String]: The path of the resource's manifest page in the web console, where its manifest can be "
            "edited, derived from its record locator. None if it has no page, or if the user may not read it. "
            "Read only."
        ),
    )

    detailUrl: Optional[str] = Field(
        default=None,
        description=(
            "detailUrl[String]: The path of the api of the resource's detail in the web console: its manifest, "
            "the resources that it uses and those that use it. See "
            "smarter.apps.backoffice.dashboard.console_pages.resource_detail_url(). None if the user may not read it, "
            "or on a public page. Read only."
        ),
    )

    readable: bool = Field(
        default=True,
        description="readable[Boolean]: Whether the user may read the resource. Read only.",
    )

    children: List["SAMDependencyTreeNode"] = Field(
        default_factory=list,
        description="children[List]: The resources that this resource uses, each with its own tree. Read only.",
    )


def node_name(instance: models.Model) -> Optional[str]:
    """Return a resource's name in a dependency tree.

    It is the resource's ``name``. An Extension, which has no name, has its slug, e.g. ``weather``,
    which is how its manifest and the extension registry identify it.

    :param instance: The resource's Django ORM instance.
    :return: The name, or None if the resource has neither a name nor a slug.
    """
    name = getattr(instance, "name", None)
    if name:
        return name
    slug = getattr(instance, "slug", None)
    if slug:
        return slug
    return None


def node_owner(instance: models.Model) -> Optional[str]:
    """Return who owns a resource of a dependency tree, as the web console names a person.

    It is the full name and username of the user of the resource's ``user_profile``, e.g.
    ``Ada Lovelace (ada)``, or the username alone if the user has no name. An Extension, which no
    user owns, has its publisher.

    :param instance: The resource's Django ORM instance.
    :return: The owner, or None if the resource has none, e.g. a Budget.
    """
    user_profile = getattr(instance, "user_profile", None)
    user = getattr(user_profile, "user", None)
    if user is None:
        publisher = getattr(instance, "publisher", None)
        if publisher:
            return str(publisher)
        return None
    full_name = user.get_full_name()
    if full_name:
        return f"{full_name} ({user.username})"
    return user.username


def with_owners(rows: Iterable[models.Model]) -> Iterable[models.Model]:
    """
    Return the rows with their owners' user profiles and users, read in the same query.

    :func:`node_owner` reads each row's ``user_profile.user``, which would otherwise be two more
    queries per node.

    :param rows: The rows, usually a QuerySet.
    :returns: The QuerySet with ``select_related("user_profile__user")`` when its model has a
        ``user_profile`` foreign key, else the rows as they are.
    """
    if not isinstance(rows, models.QuerySet):
        return rows
    field_names = set()
    for field in rows.model._meta.get_fields():  # pylint: disable=protected-access
        if field.many_to_one:
            field_names.add(field.name)
    if "user_profile" not in field_names:
        return rows
    try:
        rows_with_owners = rows.select_related("user_profile__user")
    except TypeError:
        # e.g. a values() QuerySet, which can't select related rows.
        return rows
    return rows_with_owners


class DependencyTree:
    """
    Builds the nodes of dependency trees, as one user may see them.

    A resource that the user may not read is a locked node: its kind and record locator, and no children.

    :param user: The user who reads the tree, or None to read every resource, e.g. in a management command.
    """

    def __init__(self, user: Optional[AbstractBaseUser | AnonymousUser]):
        self.user = user

    def node(
        self,
        kind: str,
        instance: models.Model,
        ancestors: frozenset[Optional[str]] = frozenset(),
        recursive: bool = True,
        readable: Optional[bool] = None,
    ) -> SAMDependencyTreeNode:
        """Return one resource's node, with the nodes of the resources that it uses.

        The children are the resources that the resource uses, as its kind's broker's
        :meth:`~smarter.lib.manifest.broker.AbstractBroker.references` lists them, and theirs are the
        resources that they use, down to the resources that use no others, such as Secrets. A resource
        that two others use is in the tree twice, once under each. A resource that is already one of
        its own ancestors is a leaf, so that a cycle ends.

        Each node has the kind's icon, from :func:`smarter.apps.core.platform.sam.kinds.sam_kind_icon`, the
        resource's owner, its record locator, the path of its manifest page in the web console, from
        :func:`~smarter.apps.backoffice.dashboard.console_pages.console_url`, and the url of its detail, from
        :func:`~smarter.apps.backoffice.dashboard.console_pages.resource_detail_url`.

        :param kind: The SAM kind of the resource, e.g. ``SAMKinds.LLM_CLIENT.value``.
        :param instance: The resource's Django ORM instance.
        :param ancestors: The record locators of the resource's ancestors in the tree.
        :param recursive: Whether the node has the nodes of the resources that it uses. A node without them
            describes the resource alone, e.g. one of the resources that depend on another, in a list.
        :param readable: Whether the user may read the resource, when the caller already knows, e.g. for a
            whole group of siblings at once. None checks it with :meth:`readable`.
        :return: The node.
        :raises SAMBrokerNotImplementedError: If a broker in the tree does not implement ``references()``.
        """
        record_locator: Optional[str] = getattr(instance, "record_locator", None)
        icon = sam_kind_icon(kind)
        if readable is None:
            readable = self.readable(instance)
        if not readable:
            return SAMDependencyTreeNode(kind=kind, icon=icon, recordLocator=record_locator, readable=False)
        children: List[SAMDependencyTreeNode] = []
        broker_class = Brokers.get_broker(kind)
        if recursive and broker_class is not None and record_locator not in ancestors:
            path = ancestors | {record_locator}
            for child_kind, rows in broker_class.references(instance):
                rows_with_owners = with_owners(rows)
                unique = {row.pk: row for row in rows_with_owners}
                siblings = list(unique.values())
                readable_pks = self.readable_pks(siblings)
                for row in siblings:
                    row_kind = child_kind
                    if not row_kind:
                        # each row has its own kind, e.g. a plugin's PluginMeta.
                        row_kind = str(getattr(row.kind, "value", row.kind))  # type: ignore[attr-defined]
                    row_readable = None
                    if readable_pks is not None:
                        row_readable = row.pk in readable_pks
                    child = self.node(row_kind, row, path, readable=row_readable)
                    children.append(child)
        return SAMDependencyTreeNode(
            kind=kind,
            icon=icon,
            name=node_name(instance),
            owner=node_owner(instance),
            recordLocator=record_locator,
            url=console_url(record_locator),
            detailUrl=resource_detail_url(kind, record_locator),
            children=sorted(children, key=lambda node: (node.kind, node.name or "")),
        )

    def readable_pks(self, rows: List[models.Model]) -> Optional[set]:
        """
        Return the primary keys of the rows that the user may read, with one query.

        :param rows: Sibling rows of a dependency tree.
        :returns: The readable rows' primary keys, or None when each row must be checked by
            :meth:`readable`: without a user, for rows of several models, or for a model whose
            manager has no read permissions.
        """
        if self.user is None:
            return None
        if not rows:
            return None
        model_classes = set()
        for row in rows:
            model_classes.add(type(row))
        if len(model_classes) != 1:
            return None
        model_class = model_classes.pop()
        manager = model_class._default_manager  # pylint: disable=protected-access
        if not hasattr(manager, "with_read_permission_for"):
            return None
        pks = [row.pk for row in rows]
        readable_rows = manager.filter(pk__in=pks).with_read_permission_for(self.user)  # type: ignore[attr-defined]
        readable_pks = set(readable_rows.values_list("pk", flat=True))
        return readable_pks

    def readable(self, instance: models.Model) -> bool:
        """Return True if the user may read a resource of a dependency tree.

        A resource whose manager has no read permissions, e.g. an Extension, which every account
        that has it enabled may use, is readable.

        :param instance: The resource's Django ORM instance.
        :return: Whether the user may read it.
        """
        manager = type(instance)._default_manager  # pylint: disable=protected-access
        if self.user is None:
            return True
        if not hasattr(manager, "with_read_permission_for"):
            return True
        rows = manager.filter(pk=instance.pk)
        readable = rows.with_read_permission_for(self.user).exists()  # type: ignore[attr-defined]
        return readable


def dependency_tree(broker: "AbstractBroker") -> Optional[SAMDependencyTreeNode]:
    """Return the tree of every resource that a broker's resource uses, recursively, as its user may see it.

    The root is the broker's
    :attr:`~smarter.lib.manifest.broker.AbstractBroker.dependency_tree_instance`.

    :param broker: The broker of the resource at the root, with the user who reads the tree.
    :return: The tree, or None if the resource does not exist.
    :raises SAMBrokerNotImplementedError: If a broker in the tree does not implement ``references()``.
    """
    instance = broker.dependency_tree_instance
    if instance is None:
        return None
    tree = DependencyTree(broker.user)
    root = tree.node(str(broker.kind), instance)
    return root


__all__ = [
    "DependencyTree",
    "SAMDependencyTreeNode",
    "dependency_tree",
    "node_name",
    "node_owner",
    "with_owners",
]
