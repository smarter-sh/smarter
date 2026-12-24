"""
Taking a user out of an account: what it would delete, what stands in the way, and doing it.

A user belongs to an account through a :class:`~smarter.apps.core.account.models.UserProfile`, which owns the resources that
they created there. The database deletes those with the profile, so whoever removes a user is told first what would go
(:func:`owned_in_account`), and two things are never deleted this way (:func:`resources_in_the_way`):

- a resource that runs something of its own in the cloud, e.g. an LLMHost's GPU node. Its broker tears that down before it
  deletes the resource. Deleting the row alone would leave it running, with nothing left to find it by.
- a resource that someone else's uses, which a broker wouldn't delete either.

The journal, and the charges, don't refer to a profile: they stay.
"""

from dataclasses import dataclass
from typing import Iterable

from django.apps import apps
from django.db import models, transaction

from smarter.apps.core.account.models import (
    AccountContact,
    MetaDataWithOwnershipModel,
    UserProfile,
)
from smarter.apps.core.account.reports.users import owned_resource_models
from smarter.apps.core.account.signals import account_left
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
"""The kinds whose brokers destroy something in the cloud, in a Celery task, before they delete the resource."""


@dataclass(frozen=True)
class OwnedCount:
    """
    How many resources of one model a user owns in an account.

    :param name: The model's plural name, e.g. ``Secrets``.
    :param count: How many.
    """

    name: str
    count: int


def owned_in_account(user_profile: UserProfile) -> list[OwnedCount]:
    """
    Count what is deleted with a user's profile.

    :param user_profile: The user's profile in the account.
    :returns: The resources, api keys and chat sessions, by name, without those that they have none of.
    """
    # the prompt app imports the account app, so its model is looked up by name.
    prompt_model = apps.get_model("prompt", "Prompt")
    owned_models: list[type[models.Model]] = [*owned_resource_models(), prompt_model]
    counts = []
    for model in owned_models:
        count = model._default_manager.filter(user_profile=user_profile).count()
        if count:
            name = str(model._meta.verbose_name_plural)
            counts.append(OwnedCount(name=name, count=count))
    counts.sort(key=lambda owned: owned.name.lower())
    return counts


def used_by_others(rows: Iterable[models.Model], user_profile: UserProfile) -> bool:
    """
    Whether someone else owns one of some resources.

    :param rows: The resources that use another, as a broker's ``dependents()`` returns them.
    :param user_profile: The profile that owns the other.
    :returns: True if one isn't the profile's own, and so isn't deleted with it.
    """
    for row in rows:
        if getattr(row, "user_profile_id", None) != user_profile.pk:
            return True
    return False


def is_in_the_way(kind: str, resource: MetaDataWithOwnershipModel, user_profile: UserProfile) -> bool:
    """
    Whether a resource must be deleted, or no longer used, before its owner leaves the account.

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
    Return the resources that keep a user from being taken out of an account.

    :param user_profile: The user's profile in the account.
    :returns: The kind and name of each, e.g. ``LLMHost llama``, in order.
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
    Remove a user from the people whom an account writes to.

    If they were its primary contact, who is told e.g. of each deployment, its oldest other contact becomes that.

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
    Take a user out of an account, and delete everything that they own there.

    The caller checks :func:`resources_in_the_way` first.

    :param user_profile: The user's profile in the account.
    :raises django.db.models.ProtectedError: If something that stays refers to a resource of theirs.
    """
    # the vectorsearch app imports the account app, so its model is looked up by name.
    vectorsearch_model = apps.get_model("vectorsearch", "Vectorsearch")

    user_id = user_profile.user_id  # type: ignore[attr-defined]
    account_id = user_profile.account_id  # type: ignore[attr-defined]
    with transaction.atomic():
        # a Vectorsearch protects its Secret, even when both are deleted together, so it goes first.
        vectorsearch_model.objects.filter(user_profile=user_profile).delete()
        remove_contact(user_profile)
        user_profile.delete()
    account_left.send(sender=UserProfile, user_id=user_id, account_id=account_id)


__all__ = ["OwnedCount", "leave_account", "owned_in_account", "resources_in_the_way"]
