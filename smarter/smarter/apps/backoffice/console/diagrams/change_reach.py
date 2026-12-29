"""
What a change to a resource reaches: everything that uses it, directly or not.

A resource's Dependencies tab lists the resources that use it directly, and that keep it from being deleted. A change
goes further: a new password in a Secret reaches the Connection that uses it, the plugin that uses the Connection, and
the LLMClients that use the plugin, which may be another account's.

:func:`change_reach` follows the same :meth:`~smarter.apps.core.manifest.broker.AbstractBroker.dependents` that a delete
checks, from each resource to the next, and stops at what nothing uses.
"""

from typing import Optional

from django.db import models
from django.http import HttpRequest

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.console.dependency_tree import DependencyTree
from smarter.apps.backoffice.console.resource_detail import instance_of_kind, row_kind
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import Account
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.apps.core.platform.sam.kinds import kind_of_instance
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .accounts import NamedAccounts
from .contract import (
    ChangeReach,
    ReachedResource,
    ReachLevel,
)

MAX_DRAWN = 6
"""The most resources that the diagram draws at each step."""
MAX_REACHED = 500
"""The most resources that are looked for, because each costs a few queries."""


def is_live(instance: models.Model) -> Optional[bool]:
    """
    Say whether people can use a resource now.

    :param instance: The resource.
    :returns: Whether an LLMClient is deployed, or a Proxy is active, or None for what only other resources use.
    """
    if isinstance(instance, LLMClient):
        return bool(instance.deployed)
    if isinstance(instance, Proxy):
        return bool(instance.is_active)
    return None


def account_of(instance: models.Model) -> Optional[Account]:
    """
    Return the account of a resource.

    :param instance: The resource.
    :returns: Its owner's account, or None if it has no owner.
    """
    user_profile = getattr(instance, "user_profile", None)
    return getattr(user_profile, "account", None)


class ChangeReachBuilder:
    """
    Follows the resources that use a resource, step by step.

    :param request: The request of the user, who may read the resource.
    :param kind: The resource's SAM kind.
    :param instance: The resource, as a row of its kind's model.
    """

    def __init__(self, request: HttpRequest, kind: str, instance: models.Model):
        self.kind = kind
        self.instance = instance
        # the resources that the change reaches, as the request's user may see them.
        self.tree = DependencyTree(request.user)
        self.own_account = account_of(instance)
        self.accounts = NamedAccounts(request.user)  # type: ignore[arg-type]
        self.reached: dict[str, ReachedResource] = {}
        self.account_ids: set[int] = set()
        self.is_partial = False

    @staticmethod
    def broker_of(request: HttpRequest, kind: str, instance: models.Model) -> AbstractBroker:
        """
        Return a broker of the request, which says what its user may read.

        :param request: The request.
        :param kind: The resource's kind.
        :param instance: The resource.
        :returns: The broker.
        :raises ValueError: If no broker knows the kind.
        """
        broker_class = Brokers.get_broker(kind)
        if broker_class is None:
            raise ValueError(f"{kind} has no broker.")
        return broker_class(request, name=getattr(instance, "name", None), kind=kind)

    def describe(self, kind: str, row: models.Model, parent_locator: str) -> ReachedResource:
        """
        Describe a resource that the change reaches.

        :param kind: Its kind.
        :param row: The resource.
        :param parent_locator: The record locator of what it uses on the way to the resource that is changed.
        :returns: Its description, which names neither the resource nor its account to a user who may not read it.
        """
        node = self.tree.node(kind, row, recursive=False)
        account = account_of(row)
        if account is not None:
            self.account_ids.add(account.pk)
        return ReachedResource(
            node=node,
            account=self.accounts.name_of(account) if node.readable else None,
            is_other_account=account is not None and account != self.own_account,
            is_live=is_live(row),
            used_through=[parent_locator],
        )

    def next_step(self, step: list[tuple[str, models.Model]]) -> list[tuple[str, models.Model]]:
        """
        Find the resources that use those of a step, and that no earlier step has.

        :param step: The kinds and rows of the step.
        :returns: Those of the next one.
        """
        found: dict[str, tuple[str, models.Model]] = {}
        for kind, row in step:
            broker_class = Brokers.get_broker(kind)
            if broker_class is None:
                continue
            parent_locator = getattr(row, "record_locator", "")
            for group_kind, users in broker_class.dependents(row):
                for user in users:
                    locator = getattr(user, "record_locator", "")
                    if locator in found:
                        through = self.reached[locator].used_through
                        if parent_locator not in through:
                            through.append(parent_locator)
                        continue
                    if not locator or locator in self.reached or user == self.instance:
                        continue
                    if len(self.reached) >= MAX_REACHED:
                        self.is_partial = True
                        return list(found.values())
                    user_kind = row_kind(group_kind, user)
                    self.reached[locator] = self.describe(user_kind, user, parent_locator)
                    found[locator] = (user_kind, user)
        return list(found.values())

    @staticmethod
    def level_of(resources: list[ReachedResource]) -> ReachLevel:
        """
        Choose the resources of a step that the diagram draws: what people use now first, and then what it can name.

        :param resources: The resources of the step.
        :returns: The step.
        """

        def rank(resource: ReachedResource) -> tuple[bool, bool, str, str]:
            """
            Return the sort key of a resource: live before not live, readable before hidden, then by kind and name.

            :param resource: The resource.
            :returns: The key, in which False sorts first.
            """
            return (not resource.is_live, not resource.node.readable, resource.node.kind, resource.node.name or "")

        ranked = sorted(resources, key=rank)
        return ReachLevel(resources=ranked[:MAX_DRAWN], more=max(0, len(ranked) - MAX_DRAWN))

    def build(self) -> ChangeReach:
        """
        Follow the resources until nothing uses them.

        :returns: What the change reaches.
        """
        levels: list[ReachLevel] = []
        step = self.next_step([(self.kind, self.instance)])
        while step:
            locators = [row.record_locator for _, row in step]  # type: ignore[attr-defined]
            levels.append(self.level_of([self.reached[locator] for locator in locators]))
            step = self.next_step(step)
        live = [resource for resource in self.reached.values() if resource.is_live]
        return ChangeReach(
            kind=self.kind,
            name=getattr(self.instance, "name", None) or self.kind,
            is_live=is_live(self.instance),
            levels=levels,
            total=len(self.reached),
            accounts=len(self.account_ids),
            live=len(live),
            is_partial=self.is_partial,
        )


def change_reach(request: HttpRequest, instance: models.Model) -> Optional[ChangeReach]:
    """
    Describe everything that uses a resource, directly or not.

    :param request: The request, whose user may read the resource.
    :param instance: The resource.
    :returns: What a change to it reaches, or None if it isn't a SAM resource.
    """
    kind = kind_of_instance(instance)
    if not kind or Brokers.get_broker(kind) is None:
        return None
    broker = ChangeReachBuilder.broker_of(request, kind, instance)
    row = instance_of_kind(broker, kind, instance)
    if row is None:
        return None
    return ChangeReachBuilder(request, kind, row).build()


__all__ = ["MAX_DRAWN", "MAX_REACHED", "ChangeReachBuilder", "change_reach", "is_live"]
