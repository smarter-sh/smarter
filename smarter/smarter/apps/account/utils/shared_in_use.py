"""
What stops being shared with an account when its ``use_shared_resources`` is turned off, and what uses it today.

Turning the setting off changes what the account, and every account under it, may read from then on
(:mod:`smarter.apps.account.utils.hierarchy`). It doesn't undo what they built before: an LLMClient keeps the plugins and
guardrails that it is linked to, so that a live app doesn't break, or lose a guardrail, without anyone noticing. Two uses
are checked each time, though, and stop:

- an Orchestrator's LLMClients: whoever starts a run must be able to read every one.
- a Provider that is named, e.g. by an LLMClient, rather than linked: the name is looked up for each prompt.

:func:`shared_in_use` lists both, for whoever is about to turn it off. It finds them with each kind's own
``dependents()``, which a broker also uses to refuse a delete.

The list isn't cached. It is read once, by someone who is deciding whether to save, and a stale one could leave out what is
about to stop. What runs on every request, :func:`~smarter.apps.account.utils.hierarchy.readable_account_ids`, is.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterable, Iterator, Optional

from django.apps import apps
from django.db import models

from smarter.apps.account.models import Account, MetaDataWithOwnershipModel
from smarter.apps.account.utils.hierarchy import (
    descendant_ids,
    readable_account_ids,
    root_account_id,
)
from smarter.apps.api.v1.manifests.enum import SAMKinds
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

if TYPE_CHECKING:
    # the brokers import the account app.
    from smarter.lib.manifest.broker import SAMDependents

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

LINKS_TO_A_PROVIDER = (SAMKinds.PROXY.value, SAMKinds.VECTORSTORE.value)
"""The kinds that are linked to their Provider.

The others name it.
"""


@dataclass
class SharedInUse:
    """
    A shared resource, and the resources of the account and those under it that use it.

    :param kind: Its SAM kind.
    :param resource: The resource.
    :param users: What uses it, each with its kind.
    :param stops: Whether they stop working with it when it is no longer shared.
    """

    kind: str
    resource: MetaDataWithOwnershipModel
    stops: bool
    users: list[tuple[str, MetaDataWithOwnershipModel]] = field(default_factory=list)


def accounts_lost(account: Account) -> tuple[set[int], set[int]]:
    """
    Return the accounts that an account and those under it could no longer read.

    :param account: The account.
    :returns: The ids of the account and those under it, and the ids of the accounts outside them that share with any of
        them today, without the Smarter account, which always does.
    """
    branch = {account.pk, *descendant_ids(account.pk)}
    readable: set[int] = set()
    for account_id in branch:
        readable.update(readable_account_ids(account_id))
    return branch, readable - branch - {root_account_id()}


def owned_resources(account_ids: set[int]) -> Iterator[tuple[str, MetaDataWithOwnershipModel]]:
    """
    Yield every resource of some accounts, with its SAM kind.

    :param account_ids: The accounts' ids.
    :returns: The kinds and resources. A model without a manifest has none.
    """
    # the dashboard imports the account app. pylint: disable=import-outside-toplevel
    from smarter.apps.dashboard.resource_detail import kind_of_instance

    for model in apps.get_models():
        if not issubclass(model, MetaDataWithOwnershipModel):
            continue
        rows = model.objects.filter(user_profile__account_id__in=account_ids)
        for resource in rows:
            kind = kind_of_instance(resource)
            if kind is not None:
                yield kind, resource


def used_within(rows: Iterable[models.Model], branch: set[int]) -> list[MetaDataWithOwnershipModel]:
    """
    Return the resources that belong to some accounts.

    :param rows: The resources that use another, as a broker's ``dependents()`` returns them.
    :param branch: The accounts' ids.
    :returns: Those whose owner is in one of the accounts.
    """
    retval = []
    for row in rows:
        if not isinstance(row, MetaDataWithOwnershipModel):
            continue
        if row.user_profile.account_id in branch:  # type: ignore[attr-defined]
            retval.append(row)
    return retval


def stops_when_not_shared(kind: str, user_kind: str) -> bool:
    """
    Whether a use of a shared resource is checked each time, rather than when it was set up.

    :param kind: The shared resource's SAM kind.
    :param user_kind: The kind of the resource that uses it.
    :returns: True if the use stops when the resource is no longer shared.
    """
    if kind == SAMKinds.PROVIDER.value:
        return user_kind not in LINKS_TO_A_PROVIDER
    return kind == SAMKinds.LLM_CLIENT.value and user_kind == SAMKinds.ORCHESTRATOR.value


def provider_dependents(provider: MetaDataWithOwnershipModel) -> "SAMDependents":
    """
    Return what uses a shared Provider, and would lose it.

    A Provider's ``dependents()`` leaves out what names it when any other account has a Provider of the same name. Here,
    only the Smarter account's matters: every account finds that one instead, and goes on. An account's own of that name
    would do too, for that account alone, but a warning that lists too much is better than one that lists too little.

    :param provider: The Provider.
    :returns: The kinds and resources that use it.
    """
    # the brokers import the account app. pylint: disable=import-outside-toplevel
    from smarter.apps.provider.manifest.brokers.provider import SAMProviderBroker
    from smarter.apps.provider.models import Provider

    retval: "SAMDependents" = []
    for kind, rows in SAMProviderBroker.dependents(provider):  # type: ignore[arg-type]
        if kind in LINKS_TO_A_PROVIDER:
            retval.append((kind, rows))
    name = provider.name or ""
    same_name = Provider.objects.filter(name__iexact=name, is_active=True)
    if not same_name.filter(user_profile__account__account_number=SMARTER_ACCOUNT_NUMBER).exists():
        retval.extend(SAMProviderBroker.dependents_by_name(name))
    return retval


def uses_of(kind: str, resource: MetaDataWithOwnershipModel, branch: set[int]) -> list[SharedInUse]:
    """
    Return the uses of one shared resource by some accounts.

    :param kind: Its SAM kind.
    :param resource: The resource.
    :param branch: The ids of the accounts.
    :returns: At most two: the uses that go on, and those that stop.
    """
    # the brokers import the account app. pylint: disable=import-outside-toplevel
    from smarter.apps.api.v1.cli.brokers import Brokers
    from smarter.apps.dashboard.resource_detail import kind_of_instance

    broker_class: Optional[type] = Brokers.get_broker(kind)
    if broker_class is None:
        return []
    if kind == SAMKinds.PROVIDER.value:
        dependents = provider_dependents(resource)
    else:
        dependents = broker_class.dependents(resource)  # type: ignore[attr-defined]
    uses: dict[bool, SharedInUse] = {}
    for dependent_kind, rows in dependents:
        for user in used_within(rows, branch):
            # a plugin has its own kind.
            user_kind = dependent_kind or kind_of_instance(user) or ""
            stops = stops_when_not_shared(kind, user_kind)
            use = uses.setdefault(stops, SharedInUse(kind=kind, resource=resource, stops=stops))
            use.users.append((user_kind, user))
    return list(uses.values())


def shared_in_use(account: Account) -> list[SharedInUse]:
    """
    Return what an account, and those under it, use today that turning ``use_shared_resources`` off would unshare.

    :param account: The account.
    :returns: The shared resources that something uses, those that stop first, then by kind and name.
    """
    branch, lost = accounts_lost(account)
    if not lost:
        return []
    retval: list[SharedInUse] = []
    for kind, resource in owned_resources(lost):
        retval.extend(uses_of(kind, resource, branch))
    retval.sort(key=lambda use: (not use.stops, use.kind, use.resource.name or ""))
    logger.debug("account %s uses %s shared resources.", account.pk, len(retval))
    return retval


__all__ = ["SharedInUse", "shared_in_use"]
