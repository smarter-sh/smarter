"""Shortcuts for views that look up a resource with an owner, like those of :mod:`django.shortcuts`."""

from typing import Any, Type, TypeVar

from django.http import Http404
from django.shortcuts import get_object_or_404

from smarter.apps.core.account.models import MetaDataWithOwnershipModel, User

OwnedModel = TypeVar("OwnedModel", bound=MetaDataWithOwnershipModel)


def get_visible_or_404(model_class: Type[OwnedModel], user: object, **lookup: Any) -> OwnedModel:
    """
    Return a resource that a view looks up by its id or account, unless it is hidden from the user.

    Another user's private resource is hidden, so the answer is the same as for one that doesn't exist. See
    :meth:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel.restrict_readable`. The view itself checks
    everything else that the user may do, e.g. that they administer the resource's account.

    :param model_class: The resource's model.
    :param user: The user who sent the request.
    :param lookup: The lookup, e.g. ``pk=1, user_profile__account=account``.
    :returns: The resource.
    :raises Http404: If there is none, or it is hidden from the user.
    """
    if not isinstance(user, User):
        raise Http404(f"No {model_class.__name__} matches the given query.")
    rows = model_class.objects.filter(**lookup)
    visible = model_class.restrict_readable(rows, user)
    retval: OwnedModel = get_object_or_404(visible)
    return retval


__all__ = ["get_visible_or_404"]
