"""
The Clone, Rename and Delete actions on the rows of the web console's resource lists.

Each list's page offers the three actions on a resource. They call three endpoints of the resource's app, beside its
list api under ``/api/web/<app>/``: see :mod:`smarter.apps.backoffice.api.web`.

- ``clone/<id>/<new_name>/`` copies a resource that the user may read. The user owns the copy.
- ``rename/<id>/<new_name>/`` renames a resource that the user may manage.
- ``delete/<id>/`` deletes a resource that the user may manage, unless another resource uses it.

A user may manage the resources that they own. Staff and account administrators may manage all of those in their
account, and a superuser every one.

**How it works**

:meth:`SmarterListApiActionView.post` finds the resource among those on which the user may act, performs the action,
invalidates the user's cached resources, and returns the resource. If the action fails, the response is
``{"error": "..."}``, with a status that says why.

An app adds the actions with a mixin, a subclass of :class:`SmarterListApiActionView` that names the model, the
serializer and the URL parameter, and that invalidates the app's own cache. It combines the mixin with each of the
three views, for example:

.. code-block:: python

    class GuardrailListApiActionMixin(SmarterListApiActionView):
        model = Guardrail
        serializer_class = GuardrailSerializer
        id_kwarg = "guardrail_id"

        def invalidate_caches(self, user_profile: UserProfile) -> None:
            invalidate_all_cached_guardrails_for_user_profile(user_profile=user_profile)

    class GuardrailListApiCloneView(GuardrailListApiActionMixin, SmarterListApiCloneView):
        ...

An app whose resources need something else overrides :meth:`SmarterListApiCloneView.clone_row`,
:meth:`SmarterListApiRenameView.rename_row`, :meth:`SmarterListApiDeleteView.delete_row` or
:meth:`SmarterListApiActionView.serialize`. The first three can refuse the action, with a message for the user, by
raising :class:`SmarterListActionRefusedError`.

These views are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING, ClassVar, Optional

from django.db import models
from django.http import HttpRequest, JsonResponse
from rest_framework import serializers

from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.names import dependent_name
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.core.account.models import UserProfile

logger = logging.getSmarterLogger(__name__)


class SmarterListActionRefusedError(Exception):
    """
    An action on a list's row that can't be performed, such as deleting a Secret that a connection uses.

    An app raises it in its override of :meth:`SmarterListApiCloneView.clone_row`,
    :meth:`SmarterListApiRenameView.rename_row` or :meth:`SmarterListApiDeleteView.delete_row`.
    :meth:`SmarterListApiActionView.post` catches it, and returns ``{"error": message}`` with the status. The console
    shows the message to the user, so it should say what they can do about it.

    :param message: The reason, for the user.
    :param status: The status of the response: ``400``, unless another one fits better, such as ``409`` for a name
        that is taken.
    """

    def __init__(self, message: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.message = message
        self.status = status


class SmarterListApiActionView(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of the clone, rename and delete actions of a resource list.

    It has everything that the three actions share: it finds the resource that the URL names, checks that the user may
    act on it, and turns a failure into a response. An app doesn't use it as a view. It writes one mixin that inherits
    from it, and combines the mixin with :class:`SmarterListApiCloneView`, :class:`SmarterListApiRenameView` and
    :class:`SmarterListApiDeleteView`: see the module's docstring.

    The mixin must set :attr:`model`, :attr:`serializer_class` and :attr:`id_kwarg`. It overrides
    :meth:`invalidate_caches` if the app caches a user's resources. Without that, the user could still get the old
    resource from the cache.

    A new name is converted to snake case before it is used, so ``My Guardrail`` becomes ``my_guardrail``.
    """

    model: ClassVar[type[models.Model]]
    """
    The resource's model.

    Its manager must have ``with_read_permission_for()`` and ``with_ownership_permission_for()``.
    """

    serializer_class: ClassVar[type[serializers.BaseSerializer]]
    """The serializer of the list's rows, with which a cloned or renamed resource is returned."""

    id_kwarg: ClassVar[str]
    """The name of the URL parameter that has the resource's id, e.g. ``guardrail_id``."""

    lookup_field: ClassVar[str] = "id"
    """The model field that the id in the URL is compared with, e.g. ``key_id`` for an API key."""

    kind_label: ClassVar[Optional[str]] = None
    """The name of the kind of resource in messages, e.g. ``Custom domain``.

    None means the model's name.
    """

    verb: ClassVar[str]
    """The action's name in messages: ``cloning``, ``renaming`` or ``deleting``."""

    takes_new_name: ClassVar[bool] = True
    """Whether the URL has a ``new_name`` parameter.

    If so, a request without one is refused.
    """

    owner_only: ClassVar[bool] = True
    """
    Whether the user must be allowed to manage the resource, as to rename or delete it.

    If it is False, the user needs only to be allowed to read the resource, as to clone it.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return a formatted string of the class name for logging purposes.

        :returns: The subclass's module, formatted, then its name and instance id.
        """
        return f"{self.formatted_text(self.__class__.__module__)}.{self.__class__.__name__}[{id(self)}]"

    @property
    def label(self) -> str:
        """
        Return the name of the kind of resource, for messages.

        :returns: :attr:`kind_label`, or the model's name if it is None.
        """
        if self.kind_label:
            return self.kind_label
        return self.model.__name__

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Invalidate the app's cached resources of the user, after an action changed one.

        By default, nothing is done.

        An app that caches a user's resources overrides it, for example with
        ``invalidate_all_cached_guardrails_for_user_profile()``. The list's own cached pages don't need it, because
        signals invalidate them: see :func:`smarter.lib.django.listview_cache.connect_listview_cache`.

        :param user_profile: The user's profile.
        """

    def serialize(self, row: models.Model) -> SmarterDictType:
        """
        Return a resource in the same form as the rows of the list.

        :param row: The resource.
        :returns: The data of :attr:`serializer_class`.
        """
        serializer = self.serializer_class(row, context={"request": self.request})
        data = dict(serializer.data)
        return data

    def find(self, user_profile: "UserProfile", row_id: str) -> Optional[models.Model]:
        """
        Return the resource that the URL names, if the user may perform the action on it.

        :param user_profile: The user's profile.
        :param row_id: The id in the URL.
        :returns: The resource. None if it doesn't exist, or the user may not perform the action.
        """
        manager = getattr(self.model, "objects")
        if self.owner_only:
            queryset = manager.with_ownership_permission_for(user_profile.user)
        else:
            queryset = manager.with_read_permission_for(user_profile.user)
        row = queryset.filter(**{self.lookup_field: row_id}).first()
        return row

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Perform the action, and return its response.

        Each of the three actions implements it.

        :param user_profile: The user's profile.
        :param row: The resource.
        :param new_name: The new name from the URL, in snake case. Empty for an action without one.
        :returns: The response.
        :raises SmarterListActionRefusedError: If the action can't be performed.
        """
        raise NotImplementedError

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Find the resource that the URL names, and perform the action on it.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The URL's parameters: :attr:`id_kwarg` and, for a clone or a rename, ``new_name``.
        :returns: The action's response; ``400`` if a parameter is missing or the action is refused; ``403`` without a
            user profile; ``404`` if the resource doesn't exist or the user may not act on it; or ``500`` for an
            unexpected error.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return JsonResponse({"error": "A user profile is required."}, status=HTTPStatus.FORBIDDEN)
        row_id = kwargs.get(self.id_kwarg)
        new_name = ""
        if self.takes_new_name:
            new_name = self.to_snake_case(str(kwargs.get("new_name") or "").strip())
        if not row_id or (self.takes_new_name and not new_name):
            logger.warning("Missing parameters: %s=%s, new_name=%s", self.id_kwarg, row_id, new_name)
            message = f"{self.id_kwarg} is required."
            if self.takes_new_name:
                message = f"{self.id_kwarg} and new_name are required."
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)

        row = self.find(user_profile, row_id)
        if row is None:
            logger.warning("%s with id %s not found for %s.", self.label, row_id, self.verb)
            return JsonResponse({"error": f"{self.label} with id {row_id} not found."}, status=HTTPStatus.NOT_FOUND)

        try:
            return self.act(user_profile, row, new_name)
        except SmarterListActionRefusedError as e:
            logger.warning("Refused %s %s with id %s: %s", self.verb, self.label, row_id, e.message)
            return JsonResponse({"error": e.message}, status=e.status)
        except CLIENT_ERROR_TYPES as e:
            logger.warning("Error %s %s with id %s: %s", self.verb, self.label, row_id, e)
            fallback = f"An error occurred while {self.verb} the {self.label}."
            message = client_error_message(e, fallback)
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("Error %s %s with id %s", self.verb, self.label, row_id, exc_info=True)
            message = f"An unknown error occurred while {self.verb} the {self.label}."
            return JsonResponse({"error": message}, status=HTTPStatus.INTERNAL_SERVER_ERROR)


class SmarterListApiCloneView(SmarterListApiActionView):
    """
    Clone a resource: ``POST /api/web/<app>/clone/<id>/<new_name>/``.

    The user may clone any resource that they may read, including one that is shared with them. They own the clone,
    which is how a user gets a version of a shared resource that they can change. The response is the clone, in the
    same form as the rows of the list.

    An app inherits from it together with its mixin. By default, the clone is made by the model's ``clone()`` method.
    An app whose model has none, or whose clone needs more, overrides :meth:`clone_row`.
    """

    verb = "cloning"
    owner_only = False

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Clone a resource, with its model's ``clone()`` method.

        :param user_profile: The owner of the clone.
        :param row: The resource.
        :param new_name: The clone's name.
        :returns: The clone.
        :raises SmarterListActionRefusedError: If the resource can't be cloned.
        """
        clone = getattr(row, "clone")(new_name=new_name, user_profile=user_profile)
        return clone

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Clone the resource, and return the clone.

        :param user_profile: The owner of the clone.
        :param row: The resource.
        :param new_name: The clone's name.
        :returns: The clone, in the same form as the rows of the list.
        """
        clone = self.clone_row(user_profile, row, new_name)
        self.invalidate_caches(user_profile)
        data = self.serialize(clone)
        return JsonResponse(data, status=HTTPStatus.OK)


class SmarterListApiRenameView(SmarterListApiActionView):
    """
    Rename a resource: ``POST /api/web/<app>/rename/<id>/<new_name>/``.

    Only a user who may manage the resource can rename it: its owner, staff and administrators of its account, and
    superusers. For anyone else, the response is ``404``, even if they may read the resource. The response is the
    renamed resource, in the same form as the rows of the list.

    An app inherits from it together with its mixin. By default, the model's ``rename()`` method does the work. An app
    overrides :meth:`rename_row` to do it another way.
    """

    verb = "renaming"

    def rename_row(self, row: models.Model, new_name: str) -> None:
        """
        Rename a resource, with its model's ``rename()`` method.

        :param row: The resource.
        :param new_name: Its new name.
        :raises SmarterListActionRefusedError: If the resource can't be renamed, for example because the name is
            taken.
        """
        getattr(row, "rename")(new_name=new_name)

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Rename the resource, and return it.

        :param user_profile: The user's profile.
        :param row: The resource.
        :param new_name: Its new name.
        :returns: The resource, in the same form as the rows of the list.
        """
        self.rename_row(row, new_name)
        self.invalidate_caches(user_profile)
        data = self.serialize(row)
        return JsonResponse(data, status=HTTPStatus.OK)


class SmarterListApiDeleteView(SmarterListApiActionView):
    """
    Delete a resource: ``POST /api/web/<app>/delete/<id>/``.

    Only a user who may manage the resource can delete it: its owner, staff and administrators of its account, and
    superusers. For anyone else, the response is ``404``, even if they may read the resource. The response is
    ``{"message": "..."}``, which confirms the deletion.

    A resource that another one uses can't be deleted, as with ``smarter delete``. The response is then ``400``, and
    names the resources in the way (:meth:`refuse_if_in_use`). The list's ``can_delete`` follows the same rule, so the
    console normally doesn't offer the deletion.

    An app inherits from it together with its mixin. It overrides :meth:`delete_row` if a resource can't be deleted for
    another reason, or if something outside the database must be deleted too.
    """

    verb = "deleting"
    takes_new_name = False

    def kind_of(self, row: models.Model) -> Optional[str]:
        """
        Return a resource's SAM kind: that of the list's serializer, or else the resource's own, as a plugin has.

        :param row: The resource.
        :returns: The kind, e.g. ``Secret``, or None if neither is set.
        """
        serializer_meta = getattr(self.serializer_class, "Meta", None)
        kind = getattr(serializer_meta, "kind", None)
        if kind is None:
            kind = getattr(row, "kind", None)
        return getattr(kind, "value", kind)

    def refuse_if_in_use(self, user_profile: "UserProfile", row: models.Model) -> None:
        """
        Refuse to delete a resource that other resources use, because they would break or be deleted with it.

        The ``dependents()`` of the kind's broker finds them, for this view and for ``smarter delete`` alike. The
        message names those of the user's own account, or all of them for a superuser. It gives only the number of the
        others, because their names are another account's business.

        :param user_profile: The user's profile.
        :param row: The resource.
        :raises SmarterListActionRefusedError: If another resource uses it.
        """
        kind = self.kind_of(row)
        broker_class = registry.get_broker(kind) if kind else None
        if broker_class is None:
            logger.warning("no broker for kind %s, so the dependencies of id %s are not checked.", kind, row.pk)
            return

        names = set()
        hidden = set()
        for dependents_kind, dependents in broker_class.dependents(row):
            for dependent in dependents:
                # a plugin's row has a kind of its own
                dependent_kind = dependents_kind or getattr(dependent, "kind", None)
                dependent_kind = getattr(dependent_kind, "value", dependent_kind)
                owner = getattr(dependent, "user_profile", None)
                is_own_account = owner is not None and owner.account_id == user_profile.account_id  # type: ignore
                if is_own_account or user_profile.user.is_superuser:
                    names.add(f"{dependent_kind} {dependent_name(dependent) or dependent.pk}")
                else:
                    hidden.add((dependent_kind, dependent.pk))
        if not names and not hidden:
            return

        users = sorted(names)
        if hidden:
            users.append(f"{len(hidden)} in other accounts")
        name = getattr(row, "name", row.pk)
        raise SmarterListActionRefusedError(
            f"{self.label} {name} cannot be deleted while other resources use it: {', '.join(users)}. "
            "Delete them, or remove their references to it, first."
        )

    def delete_row(self, row: models.Model) -> str:
        """
        Delete a resource from the database.

        :param row: The resource.
        :returns: The message that confirms the deletion.
        :raises SmarterListActionRefusedError: If the resource can't be deleted.
        """
        row_id = getattr(row, self.lookup_field)
        row.delete()
        message = f"{self.label} with id {row_id} deleted successfully."
        return message

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Delete the resource, and return a message that confirms it.

        :param user_profile: The user's profile.
        :param row: The resource.
        :param new_name: Always empty.
        :returns: ``{"message": "..."}``.
        :raises SmarterListActionRefusedError: If another resource uses it, or :meth:`delete_row` refuses.
        """
        self.refuse_if_in_use(user_profile, row)
        message = self.delete_row(row)
        self.invalidate_caches(user_profile)
        return JsonResponse({"message": message}, status=HTTPStatus.OK)


__all__ = [
    "SmarterListActionRefusedError",
    "SmarterListApiActionView",
    "SmarterListApiCloneView",
    "SmarterListApiDeleteView",
    "SmarterListApiRenameView",
]
