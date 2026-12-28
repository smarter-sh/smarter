"""
Removing a user from an account: what it would delete, what prevents it, and the removal itself.

A user belongs to an account through a :class:`~smarter.apps.core.account.models.UserProfile`, which owns the resources
that they created there. The database deletes those resources with the profile, so an administrator must see what would
be deleted before they confirm, and some resources must not be deleted this way at all.

**How it works**

:mod:`smarter.apps.core.account.api.web.user_accounts` serves the web console's page for this, and calls the functions
in order:

1. :func:`resources_in_the_way` lists the resources that prevent the removal. The administrator must deal with these
   first.
2. :func:`owned_in_account` counts what would be deleted, by the name of the model, e.g. 3 Secrets.
3. :func:`leave_account` deletes the profile and everything that it owns, removes the user from the account's contacts,
   and sends ``account_left``.

**Rules**

Two kinds of resource are never deleted this way:

- **A resource that runs something of its own in the cloud**, e.g. an LLMHost's GPU node. Its broker destroys the
  infrastructure before it deletes the resource. Deleting only the database row would leave the infrastructure running,
  with no record of it.
- **A resource that someone else's resource uses**, which a broker wouldn't delete either.

The journal and the charges don't refer to a profile, so they are kept.
"""

from dataclasses import dataclass
from typing import Iterable

from django.db import models, transaction

from smarter.apps.core.account.models import (
    AccountContact,
    MetaDataWithOwnershipModel,
    UserProfile,
)
from smarter.apps.core.account.reports.users import owned_resource_models
from smarter.apps.core.account.signals import account_left
from smarter.apps.core.platform import services
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

KINDS_WITH_INFRASTRUCTURE = (
    SAMKinds.LLM_HOST.value,
    SAMKinds.LLM_HOST_COMPUTE.value,
    SAMKinds.VECTORSTORE.value,
)
"""The kinds whose brokers destroy cloud infrastructure, in a Celery task, before they delete the resource."""

CHAT_SESSIONS_NAME = "Prompts"
"""The name under which :func:`owned_in_account` counts the user's chat sessions."""


@dataclass(frozen=True)
class OwnedCount:
    """
    The number of resources of one model that a user owns in an account.

    :func:`owned_in_account` returns one for each model of which the user has at least one row. The web console shows
    them to an administrator who is about to remove the user from the account, because all of these are deleted with the
    user's profile.

    :param name: The model's plural name, e.g. ``Secrets``.
    :param count: The number of rows, which is never 0.
    """

    name: str
    count: int


def owned_in_account(user_profile: UserProfile) -> list[OwnedCount]:
    """
    Count what is deleted with a user's profile.

    :param user_profile: The user's profile in the account.
    :returns: The number of resources, API keys and chat sessions, sorted by name. A model of which the user owns
        nothing is left out.
    """
    counts = []
    for model in owned_resource_models():
        count = model._default_manager.filter(user_profile=user_profile).count()
        if count:
            name = str(model._meta.verbose_name_plural)
            counts.append(OwnedCount(name=name, count=count))
    session_count = services.chat_session_count(user_profile)
    if session_count:
        counts.append(OwnedCount(name=CHAT_SESSIONS_NAME, count=session_count))
    counts.sort(key=lambda owned: owned.name.lower())
    return counts


def used_by_others(rows: Iterable[models.Model], user_profile: UserProfile) -> bool:
    """
    Return whether any of some resources belongs to someone else.

    :param rows: The resources that use another, as a broker's ``dependents()`` returns them.
    :param user_profile: The profile that owns the other.
    :returns: True if at least one isn't the profile's own, and so isn't deleted with it.
    """
    for row in rows:
        if getattr(row, "user_profile_id", None) != user_profile.pk:
            return True
    return False


def is_in_the_way(kind: str, resource: MetaDataWithOwnershipModel, user_profile: UserProfile) -> bool:
    """
    Return whether a resource prevents its owner from leaving the account.

    :param kind: Its SAM kind.
    :param resource: The resource.
    :param user_profile: Its owner.
    :returns: True if it runs something in the cloud, or someone else's resource uses it.
    """
    if kind in KINDS_WITH_INFRASTRUCTURE:
        return True
    broker_class = registry.get_broker(kind)
    if broker_class is None:
        return False
    for _kind, rows in broker_class.dependents(resource):
        if used_by_others(rows, user_profile):
            return True
    return False


def resources_in_the_way(user_profile: UserProfile) -> list[str]:
    """
    Return the resources that prevent a user from being removed from an account.

    :param user_profile: The user's profile in the account.
    :returns: The kind and name of each, e.g. ``LLMHost llama``, sorted.
    """
    # the dashboard imports the account app. pylint: disable=import-outside-toplevel
    from smarter.apps.core.platform.sam.kinds import kind_of_instance

    names = []
    for model in owned_resource_models():
        for resource in model._default_manager.filter(user_profile=user_profile):
            kind = kind_of_instance(resource)
            if kind is not None and is_in_the_way(kind, resource, user_profile):
                names.append(f"{kind} {resource.name}")
    return sorted(names)


def remove_contact(user_profile: UserProfile) -> None:
    """
    Remove a user from the contacts of an account.

    If the user was the primary contact, who is notified of each deployment, for example, the account's oldest remaining
    contact becomes the primary contact.

    :param user_profile: The user's profile in the account.
    """
    email = user_profile.user.email
    if not email:
        return
    contacts = AccountContact.objects.filter(account_id=user_profile.account_id)  # type: ignore[attr-defined]
    contact = contacts.filter(email__iexact=email).first()
    if contact is None:
        return
    was_primary = contact.is_primary
    contact.delete()
    if not was_primary:
        return
    successor = contacts.order_by("pk").first()
    if successor is not None:
        # updated directly: saving a contact can send the welcome email.
        AccountContact.objects.filter(pk=successor.pk).update(is_primary=True)


def leave_account(user_profile: UserProfile) -> None:
    """
    Remove a user from an account, and delete everything that they own there.

    The caller checks :func:`resources_in_the_way` first. The deletion runs in one transaction, and ``account_left`` is
    sent after it. The user itself is kept, with their profiles in other accounts.

    :param user_profile: The user's profile in the account.
    :raises django.db.models.ProtectedError: If a resource that is kept refers to one of theirs.
    """
    # the vectorsearch app imports the account app, so its model comes from the registry.
    vectorsearch_model = registry.get_model(SAMKinds.VECTORSEARCH.value)

    user_id = user_profile.user_id  # type: ignore[attr-defined]
    account_id = user_profile.account_id  # type: ignore[attr-defined]
    with transaction.atomic():
        # a Vectorsearch protects its Secret, even when both are deleted together, so it goes first.
        vectorsearch_model._default_manager.filter(user_profile=user_profile).delete()
        remove_contact(user_profile)
        user_profile.delete()
    account_left.send(sender=UserProfile, user_id=user_id, account_id=account_id)


__all__ = ["OwnedCount", "leave_account", "owned_in_account", "resources_in_the_way"]
