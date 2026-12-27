"""
How a REST API view finds a resource without revealing one that its owner keeps private.

A user can keep a resource private, such as an LLMClient that they are still testing. A colleague in the same account
who guesses its id must not be able to read it, or even to learn that it exists. An error such as "you may not read
this" would already reveal that.

:func:`get_visible_or_404` therefore answers both cases in the same way. It is used like Django's ``get_object_or_404``,
but also takes the user, and raises a 404 for a resource that is hidden from them. A view that calls Django's own
function instead has to remember the check, and one that forgets it exposes private resources.

**How it works**

For example, a view of LLMClients that receives an id in its URL calls:

.. code-block:: python

    llmclient = get_visible_or_404(LLMClient, request.user, pk=llmclient_id, user_profile__account=self.account)

- For the owner, and for a superuser, it returns the LLMClient.
- For a colleague, it raises ``Http404`` if the LLMClient is private. A kind of resource can have further rules: an
  LLMClient that only the platform's staff may use is hidden from everyone else too.
- For an anonymous user, it always raises ``Http404``.

**Limits**

The function decides only whether the user may see the resource. The view must check whether they may change it, and
must restrict the lookup to an account if necessary, as the example does.
"""

from typing import Any, Type, TypeVar

from django.http import Http404
from django.shortcuts import get_object_or_404

from smarter.apps.core.account.models import MetaDataWithOwnershipModel, User

OwnedModel = TypeVar("OwnedModel", bound=MetaDataWithOwnershipModel)


def get_visible_or_404(model_class: Type[OwnedModel], user: object, **lookup: Any) -> OwnedModel:
    """
    Return the resource that matches a lookup, or raise a 404 if there is none or it is hidden from the user.

    Another user's private resource is hidden, and the response is the same as for a resource that doesn't exist. See
    :meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.restrict_readable`.
    The view must check any other permission itself, e.g. that the user administers the resource's account.

    :param model_class: The resource's model.
    :param user: The user who sent the request. Anything other than a ``User``, such as an anonymous user, sees nothing.
    :param lookup: The lookup, e.g. ``pk=1, user_profile__account=account``.
    :returns: The resource.
    :raises Http404: If no resource matches, or the resource is hidden from the user.
    """
    if not isinstance(user, User):
        raise Http404(f"No {model_class.__name__} matches the given query.")
    rows = model_class.objects.filter(**lookup)
    visible = model_class.restrict_readable(rows, user)
    retval: OwnedModel = get_object_or_404(visible)
    return retval


__all__ = ["get_visible_or_404"]
