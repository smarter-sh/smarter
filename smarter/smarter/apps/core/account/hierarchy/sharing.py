"""
The sharing rules of the account tree: whose resources an account may read, and which resource a name refers to.

Accounts form a tree (:doc:`ADR-036 </adr/036-account-hierarchy>`). Each
:class:`~smarter.apps.core.account.models.Account` has a ``parent``, and the Smarter account is the root: an account
whose ``parent`` is null is directly under it. A manifest refers to other resources by name, for example a plugin to its
connection, so the platform needs one rule that says which accounts' resources are in reach, and which one is meant when
several have the same name. This module is that rule, for every shared kind of resource.

**The rules**

- **Who shares**: an account's ``share_scope`` names the audience of its resources: itself or one of its ancestors,
  whose whole subtree may then read them. Null means that the account shares nothing. A user profile may read the
  resources of an account X if the profile's account is X, or is ``X.share_scope`` or one of its descendants.
- **Who refuses**: an account whose ``use_shared_resources`` is off limits itself, and every account under it, to the
  accounts of its own subtree and the Smarter account (:func:`shared_resources_boundary`).
- **Which name wins**: the nearest resource, as Python resolves a name against its scopes
  (:doc:`ADR-043 </adr/043-name-resolution>`).

**What it provides**

- **The readable accounts**: :func:`readable_account_ids` returns them, nearest first, and caches them.
  :class:`~smarter.apps.core.account.models.Account` calls :func:`invalidate_readable_account_ids` when the tree
  changes.
- **The resolver**: :func:`resolve_by_name` returns the resource that a name refers to, or raises ``DoesNotExist``.
  :func:`resolve_by_name_or_none` returns None instead.
- **The tree itself**: :func:`root_account_id`, :func:`ancestor_ids` and :func:`descendant_ids`.

**How it works**

For example, an IT department shares a SqlConnection named ``stackademy_hr`` with its whole company. A user in the HR
department of the same company applies a plugin that names it:

.. code-block:: python

    from smarter.apps.core.account.hierarchy.sharing import readable_account_ids, resolve_by_name

    # HR's own account first, then the IT department's, then the Smarter account's
    account_ids = readable_account_ids(user_profile.account_id)

    # the IT department's connection, unless HR has one of the same name, which is nearer
    connection = resolve_by_name(SqlConnection.objects, "stackademy_hr", user_profile)

This module decides access by account only. A resource can also be private to its owner:
:meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.restrict_readable`
hides it, and :func:`resolve_by_name` applies that rule as well.
"""

from typing import TYPE_CHECKING, Optional, TypeVar

from cache_results import cache_results

from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

if TYPE_CHECKING:
    from smarter.apps.core.account.models import (
        MetaDataWithOwnershipModel,
        SmarterQuerySetWithPermissions,
        UserProfile,
    )

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

MAX_ACCOUNT_TREE_DEPTH = 32
"""
The maximum number of levels in the account tree.

An organization's chart is a few levels deep, far below the limit. The limit stops the walk up the
tree from running forever if a direct edit of the database creates a cycle.
"""

READABLE_ACCOUNTS_CACHE_TIMEOUT = 60 * 60
"""
The time, in seconds, for which the ids of the accounts that an account may read are cached.

:class:`~smarter.apps.core.account.models.Account` clears them when the tree or its sharing changes. The timeout matters
only after a direct edit of the database, which bypasses ``Account.save()``: it limits how long the old ids are used.
"""

_RT = TypeVar("_RT", bound="MetaDataWithOwnershipModel")


def root_account_id() -> Optional[int]:
    """
    Return the id of the root of the account tree, the Smarter account.

    :returns: The Smarter account's id, or None if this platform has not created it yet.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import Account

    try:
        root = Account.get_cached_object(account_number=SMARTER_ACCOUNT_NUMBER)
    except Account.DoesNotExist:
        return None
    if root is None:
        return None
    return root.pk


def ancestor_ids(account_id: int) -> list[int]:
    """
    Return the ids of an account and its ancestors, nearest first, ending with the root.

    It reads each account's parent from the database, not from the cache, so that
    :meth:`Account.save() <smarter.apps.core.account.models.Account.save>` can validate a change to the tree against the
    tree as it is.

    :param account_id: The account's id.
    :returns: ``[account_id, parent_id, grandparent_id, ..., root_id]``. An account whose ``parent`` is null
        is directly under the root. The root's own list is ``[root_id]``.
    :raises ValueError: if the walk up the tree meets an account twice, or goes deeper than
        :data:`MAX_ACCOUNT_TREE_DEPTH`.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import Account

    retval: list[int] = []
    current_id: Optional[int] = account_id
    while current_id is not None:
        if current_id in retval:
            raise ValueError(f"The account tree has a cycle at account id {current_id}.")
        if len(retval) >= MAX_ACCOUNT_TREE_DEPTH:
            raise ValueError(
                f"The account tree is deeper than {MAX_ACCOUNT_TREE_DEPTH} levels at account id {account_id}."
            )
        retval.append(current_id)
        current_id = Account.objects.filter(pk=current_id).values_list("parent_id", flat=True).first()

    root_id = root_account_id()
    if root_id is not None and root_id not in retval:
        retval.append(root_id)
    return retval


def descendant_ids(account_id: int) -> list[int]:
    """
    Return the ids of the accounts under an account, at any depth, nearest first.

    It reads the database, not the cache, with one query per level.

    :param account_id: The account's id.
    :returns: The ids of its children, their children, and so on, without its own. For the root, the ids of every other
        account, including those whose ``parent`` is null.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import Account

    if account_id == root_account_id():
        others = Account.objects.exclude(pk=account_id).order_by("pk")
        return list(others.values_list("pk", flat=True))
    retval: list[int] = []
    level = [account_id]
    while level:
        children = Account.objects.filter(parent_id__in=level).order_by("pk").values_list("pk", flat=True)
        # an account that was met already is a cycle, which only a direct database edit could create.
        level = [child_id for child_id in children if child_id != account_id and child_id not in retval]
        retval.extend(level)
    return retval


def shared_resources_boundary(ancestors: list[int]) -> Optional[int]:
    """
    Return the nearest account that refuses shared resources, among an account and its ancestors.

    The nearest one is the strictest, because its subtree is within those of the accounts above it.

    :param ancestors: The account and its ancestors, nearest first: see :func:`ancestor_ids`.
    :returns: The id of the account whose ``use_shared_resources`` is off, or None if there is none. It is never the
        root, because every account is under the root.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import Account

    refusing = Account.objects.filter(pk__in=ancestors, use_shared_resources=False)
    refusing_ids = set(refusing.values_list("pk", flat=True))
    refusing_ids.discard(root_account_id())  # type: ignore[arg-type]
    for ancestor_id in ancestors:
        if ancestor_id in refusing_ids:
            return ancestor_id
    return None


def within_boundary(account_ids: list[int], boundary_id: int) -> set[int]:
    """
    Return the accounts that remain readable under an account whose ``use_shared_resources`` is off.

    :param account_ids: The accounts that share with it, or with an account under it.
    :param boundary_id: The account whose ``use_shared_resources`` is off.
    :returns: Those in its subtree, and the Smarter account, which has the platform's Providers.
    """
    allowed = {boundary_id, *descendant_ids(boundary_id)}
    root_id = root_account_id()
    if root_id is not None:
        allowed.add(root_id)
    return allowed.intersection(account_ids)


@cache_results(timeout=READABLE_ACCOUNTS_CACHE_TIMEOUT)
def readable_account_ids(account_id: int) -> tuple[int, ...]:
    """
    Return the accounts whose resources a member of an account may read, nearest first.

    The account itself comes first. Then comes each account whose ``share_scope`` is this account or one of its
    ancestors, ordered by the distance to that ``share_scope``: an IT department that shares with its company
    comes before the Smarter account, which shares with everyone. The lower id comes first in a tie, so that the order
    is stable.

    If the account, or one above it, has ``use_shared_resources`` off, the result has only the accounts of that
    account's own subtree, and the Smarter account.

    The result is cached until :func:`invalidate_readable_account_ids`, which
    :class:`~smarter.apps.core.account.models.Account` calls whenever the tree or its sharing changes.

    :param account_id: The account's id.
    :returns: The ids of the readable accounts, nearest first.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import Account

    ancestors = ancestor_ids(account_id)
    sharing_accounts = Account.objects.filter(share_scope_id__in=ancestors).values_list("pk", "share_scope_id")

    ranked: list[tuple[int, int]] = []
    for sharing_account_id, share_scope_id in sharing_accounts:
        if sharing_account_id == account_id:
            continue
        distance = ancestors.index(share_scope_id)
        ranked.append((distance, sharing_account_id))
    ranked.sort()

    sharing_ids = [sharing_account_id for _, sharing_account_id in ranked]
    boundary_id = shared_resources_boundary(ancestors)
    if boundary_id is not None:
        allowed = within_boundary(sharing_ids, boundary_id)
        sharing_ids = [sharing_account_id for sharing_account_id in sharing_ids if sharing_account_id in allowed]
    retval = [account_id, *sharing_ids]

    logger.debug(
        "account id %s may read the resources of %s accounts.",
        account_id,
        len(retval),
    )
    return tuple(retval)


def invalidate_readable_account_ids() -> None:
    """
    Clear the cached :func:`readable_account_ids` of every account.

    A change to one account's ``parent``, ``share_scope`` or ``use_shared_resources`` can change what the members of any
    other account may read, so every entry is cleared. The tree changes rarely, so the cost is acceptable.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import Account

    account_ids = list(Account.objects.values_list("pk", flat=True))
    for account_id in account_ids:
        readable_account_ids.invalidate(account_id)  # type: ignore
    logger.debug(
        "invalidated %s accounts.",
        len(account_ids),
    )


def resolve_by_name(queryset: "SmarterQuerySetWithPermissions[_RT]", name: str, user_profile: "UserProfile") -> _RT:
    """
    Return the resource that ``name`` refers to for a user profile: the resolver of every shared kind.

    It works like Python's lookup of a name (the LEGB rule, :doc:`ADR-043 </adr/043-name-resolution>`): it searches a
    chain of scopes, nearest first, and returns the first resource of that name. The scopes are, in order:

    1. Local: the profile's own resources.
    2. Enclosing: its account's.
    3. Global: those of each account that shares with its account, nearest ``share_scope`` first.
    4. Built-in: the Smarter account's, e.g. the built-in guardrails, which is last because it shares with everyone.

    :func:`readable_account_ids` returns the accounts of scopes 2 to 4, in that order. A nearer resource hides a
    farther one of the same name, as a local variable named ``len`` hides the built-in. If two resources in the same
    scope have the name, e.g. those of two members of one account, the most recently updated one is returned.

    The scopes are the owner's, never the caller's, as Python looks names up where a function was written, not
    where it was called. Pass the profile that owns the resource that holds the name, e.g. the plugin's owner. A
    superuser reads every account, and a user with profiles in several accounts reads all of them, but a resource
    that names another, e.g. an HR department's plugin that names a Connection, must find the same one whoever
    wrote it. Otherwise the members of HR would read, through the plugin, whatever its author can.

    Another user's private resource is never returned, unless the profile's user is a superuser.

    Secrets, api keys and Extensions have narrower rules and don't use it: see ADR-043, rule 6.

    :param queryset: The resources of one kind, e.g. ``SqlConnection.objects``.
    :param name: The resource's name.
    :param user_profile: The profile that names it, e.g. a plugin's owner.
    :returns: The resource.
    :raises django.core.exceptions.ObjectDoesNotExist: the model's own ``DoesNotExist``, which subclasses it, if no
        account in the profile's tree has a resource of that name.
    """
    model = queryset.model
    readable = readable_account_ids(user_profile.account_id)  # type: ignore[attr-defined]
    candidates = queryset.filter(name=name, user_profile__account_id__in=readable).select_related("user_profile")
    candidates = model.restrict_readable(candidates, user_profile.user)
    matches = list(candidates)
    if not matches:
        raise model.DoesNotExist(f"{model.__name__} {name} does not exist, or is not shared with you.")

    # precedence() gives each candidate its place in the scope chain, as a pair that Python's min() compares item by
    # item: first the scope, 0 for the profile's own resource and 1 + the index of its account in readable
    # otherwise; then minus the time it was updated, so that among equals the newest has the lowest value.
    def precedence(resource: _RT) -> tuple[int, float]:
        """
        Return the sort key of a resource: the user's own first, then by its account's place in ``readable``.

        :param resource: The resource.
        :returns: The rank, and the time of the last change, negated, so that the newest of equals comes first.
        """
        owner_account_id = resource.user_profile.account_id  # type: ignore[attr-defined]
        if resource.user_profile_id == user_profile.pk:  # type: ignore[attr-defined]
            rank = 0
        else:
            rank = readable.index(owner_account_id) + 1
        updated_at = 0.0
        if resource.updated_at:
            updated_at = resource.updated_at.timestamp()
        return rank, -updated_at

    retval = min(matches, key=precedence)
    logger.debug(
        "%s %s resolved to id %s, owned by account id %s.",
        model.__name__,
        name,
        retval.pk,
        retval.user_profile.account_id,  # type: ignore[attr-defined]
    )
    return retval


def resolve_by_name_or_none(
    queryset: "SmarterQuerySetWithPermissions[_RT]", name: str, user_profile: "UserProfile"
) -> Optional[_RT]:
    """
    Return the resource that ``name`` refers to for a user profile, or None if there is none.

    It is :func:`resolve_by_name` for callers that report a missing resource themselves, e.g. a broker that names it in
    a not-found error.

    :param queryset: The resources of one kind, e.g. ``PluginMeta.objects``.
    :param name: The resource's name.
    :param user_profile: The profile that names it, e.g. an LLMClient's owner.
    :returns: The resource, or ``None`` if no account in the profile's tree has a resource of that name.
    """
    try:
        retval: Optional[_RT] = resolve_by_name(queryset, name, user_profile)
    except queryset.model.DoesNotExist:
        retval = None
    return retval


__all__ = [
    "MAX_ACCOUNT_TREE_DEPTH",
    "READABLE_ACCOUNTS_CACHE_TIMEOUT",
    "ancestor_ids",
    "invalidate_readable_account_ids",
    "readable_account_ids",
    "resolve_by_name",
    "resolve_by_name_or_none",
    "root_account_id",
    "shared_resources_boundary",
    "within_boundary",
]
