"""
The resources that a budget can limit: how to find one, describe it, and decide who may see its budgets.

A budget can be attached to a person, an account, an LLMClient, an API key and more. No single foreign key can refer to
all of those, so a budget refers to its resource by record locator, a short text such as ``llmclient-rc2x``. This module
converts between the locator and the resource itself.

- :func:`resource_locators_for` returns the locators for a resource. A User has one for each of their UserProfiles.
- :func:`resolve_resource` returns the resource that a locator identifies.
- :func:`nameable_kinds` returns the kinds that a Budget's manifest can name, and :func:`resource_model` the model of one.
- :func:`resource_to_manifest` describes a resource by its kind and name, as a Budget's manifest does.
- :func:`is_visible` decides whether a user may see the budgets of a resource.
"""

from typing import TYPE_CHECKING, Optional, Union

from django.contrib.auth.models import User
from smarter_types import SAMKinds

from smarter.apps.core.account.models.account import Account
from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.kinds import kind_of_instance
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.models import TimestampedModel
from smarter.lib.manifest.record_locator import models_by_record_locator_prefix
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.core.account.models.metadata_with_ownership import (
        MetaDataWithOwnershipModel,
    )


def resource_locators_for(resource: Union[str, User, TimestampedModel]) -> list[str]:
    """
    Return the record locators that a budget is attached to for a resource.

    A User has none of their own. Their charges are created for their UserProfiles, one per account that they belong to,
    so a budget for a User is attached to each of those.

    :param resource: The resource, or its record locator.
    :returns: The record locators. The list is empty for a User without a UserProfile.
    :raises SmarterValueError: If a budget can't be attached to an object of this type.
    """
    if isinstance(resource, str):
        return [resource]
    if isinstance(resource, User):
        return [user_profile.record_locator for user_profile in UserProfile.objects.filter(user=resource)]
    if isinstance(resource, TimestampedModel):
        return [resource.record_locator]
    raise SmarterValueError(f"A budget cannot be attached to {type(resource).__name__}.")


def resolve_resource(resource_locator: str) -> Optional[TimestampedModel]:
    """
    Return the resource that has a record locator, e.g. ``llmclient-rc2x``, or None.

    The model is found by the locator's prefix, in
    :func:`~smarter.lib.manifest.record_locator.models_by_record_locator_prefix`, which is built once per process.

    :param resource_locator: The record locator.
    :returns: The instance, or None if no TimestampedModel has the prefix, or the row doesn't exist.
    """
    prefix = resource_locator.split("-", 1)[0]
    model = models_by_record_locator_prefix().get(prefix)
    if model is None:
        return None
    if not issubclass(model, TimestampedModel):
        return None
    instance = model.get_object_by_locator(resource_locator)
    return instance


def nameable_kinds() -> tuple[str, ...]:
    """
    Return the kinds of resource that a Budget's manifest can name by kind and name, instead of by record locator.

    :returns: The kinds to which ``smarter_types`` says that a Budget may refer.
    """
    references = SAMKinds.BUDGET.references["resources.name"]
    return tuple(kind.value for kind in references)


def resource_model(kind: str) -> type["MetaDataWithOwnershipModel"]:
    """
    Return the Django model that holds the name and owner of a kind's resources, e.g. ``PluginMeta`` for ``SqlPlugin``.

    The kind's broker declares the model. The broker comes from the registry, in which each app registers its own, so
    the account app needs no knowledge of the apps that are built on it.

    :param kind: The kind, e.g. ``LLMClient``.
    :returns: The model.
    :raises SmarterValueError: If no broker is registered for the kind, or a user doesn't own its resources, as with
        Account and User.
    """
    # imported here because metadata_with_ownership imports this package, to check a resource's budgets.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.models.metadata_with_ownership import (
        MetaDataWithOwnershipModel,
    )

    broker_class = registry.get_broker(kind)
    if broker_class is None:
        raise SmarterValueError(f"No broker is registered for the kind {kind}.")
    model = broker_class.ORMMetaModelClass
    if not issubclass(model, MetaDataWithOwnershipModel):
        raise SmarterValueError(f"The resources of the kind {kind} have no owner.")
    return model


def resource_to_manifest(resource_locator: str) -> SmarterDictType:
    """
    Describe a resource as an entry of a Budget manifest's ``spec.resources``, which the Budget list shows too.

    :param resource_locator: The resource's record locator, e.g. ``llmclient-rc2x``.
    :returns: The resource's kind and name, and its owner's account number if it has one. A resource that no longer
        exists, or whose kind isn't one of :func:`nameable_kinds`, is described by its ``recordLocator``.
    """
    resource = resolve_resource(resource_locator)
    if isinstance(resource, Account):
        return {"kind": SAMKinds.ACCOUNT.value, "name": resource.account_number}
    if isinstance(resource, UserProfile):
        return {
            "kind": SAMKinds.USER.value,
            "name": resource.user.username,
            "accountNumber": resource.account.account_number,
        }
    if resource is not None and isinstance(getattr(resource, "user_profile", None), UserProfile):
        kind = kind_of_instance(resource)
        if kind in nameable_kinds():
            return {
                "kind": kind,
                "name": resource.name,  # type: ignore[attr-defined]
                "accountNumber": resource.user_profile.account.account_number,  # type: ignore[attr-defined]
            }
    return {"recordLocator": resource_locator}


# pylint: disable=too-many-return-statements
def is_visible(user_profile: UserProfile, resource_locator: str) -> bool:
    """
    Return whether a user may see the budgets attached to a resource.

    - A superuser may see every budget.
    - Any user may see those of their own UserProfile, and of the resources that they own.
    - A staff user may also see those of their account, its UserProfiles, and the resources of its members.

    :param user_profile: The user's UserProfile.
    :param resource_locator: The record locator of the resource.
    :returns: True if the user may see them.
    """
    user = user_profile.user
    if user.is_superuser:
        return True
    if resource_locator == user_profile.record_locator:
        return True
    if resource_locator == user_profile.account.record_locator:
        return user.is_staff
    resource = resolve_resource(resource_locator)
    if isinstance(resource, UserProfile):
        return user.is_staff and resource.account_id == user_profile.account_id  # type: ignore[attr-defined]
    owner = getattr(resource, "user_profile", None)
    if isinstance(owner, UserProfile):
        if owner.pk == user_profile.pk:
            return True
        return user.is_staff and owner.account_id == user_profile.account_id  # type: ignore[attr-defined]
    return False


__all__ = [
    "is_visible",
    "nameable_kinds",
    "resolve_resource",
    "resource_locators_for",
    "resource_model",
    "resource_to_manifest",
]
