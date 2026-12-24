"""
The clone, rename and delete apis of the web console's resource lists.

Each list page of the console offers Clone, Rename and Delete on its rows, and calls its app's three apis, siblings of
its list api under ``/api/web/<app label>/`` (see :mod:`smarter.apps.backoffice.api.web`):

- ``clone/<id>/<new_name>/``, which copies a resource that the user may read to one that they own,
- ``rename/<id>/<new_name>/``, which renames a resource that the user owns,
- ``delete/<id>/``, which deletes a resource that the user owns.

The three views here hold all of their logic: they find the resource with the user's permission, act on it, invalidate
the user's cached resources, and answer the list with the resource, or with ``{"error": "..."}`` and a status that
says what went wrong. An app subclasses each of them once, with a mixin, a subclass of :class:`SmarterListApiActionView`,
that names its model, its serializer, the url's parameter, and how its cached resources are invalidated, e.g.:

.. code-block:: python

    class GuardrailListApiActionMixin(SmarterListApiActionView):
        model = Guardrail
        serializer_class = GuardrailSerializer
        id_kwarg = "guardrail_id"

        def invalidate_caches(self, user_profile: UserProfile) -> None:
            invalidate_all_cached_guardrails_for_user_profile(user_profile=user_profile)

    class GuardrailListApiCloneView(GuardrailListApiActionMixin, SmarterListApiCloneView):
        \"\"\"Clone a Guardrail that the user may read.\"\"\"

A resource whose actions differ overrides a hook: :meth:`SmarterListApiCloneView.clone_row`,
:meth:`SmarterListApiRenameView.rename_row`, :meth:`SmarterListApiDeleteView.delete_row` or
:meth:`SmarterListApiActionView.serialize`. A hook refuses an action, with a message written for the user, by raising
:class:`SmarterListActionRefusedError`.

These views are part of Smarter's Django-React integration: see
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING, ClassVar, Optional

from django.db import models
from django.http import HttpRequest, JsonResponse
from rest_framework import serializers

from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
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
    A list action that the resource refuses, e.g. deleting a custom domain that an LLMClient uses.

    The view answers with its message, which is written for the user, and its status.

    :param message: What the user reads.
    :param status: The response's status: 400, or e.g. 409 for a name that is taken.
    """

    def __init__(self, message: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.message = message
        self.status = status


class SmarterListApiActionView(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of the clone, rename and delete apis of a resource list.

    A subclass of one of the three verbs below sets :attr:`model`, :attr:`serializer_class` and :attr:`id_kwarg`, and
    overrides :meth:`invalidate_caches` when the app caches the user's resources.
    """

    model: ClassVar[type[models.Model]]
    """The resource, whose manager has ``with_read_permission_for()`` and ``with_ownership_permission_for()``."""

    serializer_class: ClassVar[type[serializers.BaseSerializer]]
    """The serializer of the list's rows, with which a clone or a renamed resource is returned."""

    id_kwarg: ClassVar[str]
    """The url's parameter that holds the resource's id, e.g. ``guardrail_id``."""

    lookup_field: ClassVar[str] = "id"
    """The model's field that the url's id is, e.g. ``key_id`` for an API key."""

    kind_label: ClassVar[Optional[str]] = None
    """The resource's name in messages, e.g. ``Custom domain``.

    Its model's name, by default.
    """

    verb: ClassVar[str]
    """The action, in messages: ``cloning``, ``renaming`` or ``deleting``."""

    takes_new_name: ClassVar[bool] = True
    """Whether the url has a ``new_name``."""

    owner_only: ClassVar[bool] = True
    """Whether only the resource's owner may act on it.

    Anyone who may read it may clone it.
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
        Return the resource's name in messages.

        :returns: :attr:`kind_label`, or the model's name.
        """
        if self.kind_label:
            return self.kind_label
        return self.model.__name__

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Invalidate the user's cached resources of this kind, after an action changed them.

        The list's cached pages are invalidated by signals (:func:`smarter.lib.django.listview_cache.connect_listview_cache`).
        This is for the app's own caches, e.g. ``invalidate_all_cached_guardrails_for_user_profile()``.

        :param user_profile: The user's profile.
        """

    def serialize(self, row: models.Model) -> SmarterDictType:
        """
        Return a resource as the list's rows are.

        :param row: The resource.
        :returns: Its serializer's data.
        """
        serializer = self.serializer_class(row, context={"request": self.request})
        data = dict(serializer.data)
        return data

    def find(self, user_profile: "UserProfile", row_id: str) -> Optional[models.Model]:
        """
        Return the resource that the url names, if the user may act on it.

        :param user_profile: The user's profile.
        :param row_id: The url's id.
        :returns: The resource, or None.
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
        Do the action, and return the list's answer.

        :param user_profile: The user's profile.
        :param row: The resource.
        :param new_name: The url's new name, in snake case, or empty.
        :returns: The response.
        :raises SmarterListActionRefusedError: If the resource refuses it.
        """
        raise NotImplementedError

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Find the resource that the url names, act on it, and answer with the result or what went wrong.

        :param request: The request.
        :param kwargs: The url's :attr:`id_kwarg` and, for a clone or a rename, ``new_name``.
        :returns: The action's answer, 400 if a parameter is missing or the action is refused, 403 without a user
            profile, 404 if the user may not act on the resource, or 500 on an unexpected error.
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
    """Clone a resource that the user may read, to a new one that they own, named ``new_name``."""

    verb = "cloning"
    owner_only = False

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Copy a resource.

        :param user_profile: The clone's owner.
        :param row: The resource.
        :param new_name: The clone's name.
        :returns: The clone.
        :raises SmarterListActionRefusedError: If the resource can't be cloned.
        """
        clone = getattr(row, "clone")(new_name=new_name, user_profile=user_profile)
        return clone

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Clone the resource, and answer with the clone.

        :param user_profile: The clone's owner.
        :param row: The resource.
        :param new_name: The clone's name.
        :returns: The clone, as the list's rows are.
        """
        clone = self.clone_row(user_profile, row, new_name)
        self.invalidate_caches(user_profile)
        data = self.serialize(clone)
        return JsonResponse(data, status=HTTPStatus.OK)


class SmarterListApiRenameView(SmarterListApiActionView):
    """Rename a resource that the user owns to ``new_name``."""

    verb = "renaming"

    def rename_row(self, row: models.Model, new_name: str) -> None:
        """
        Rename a resource.

        :param row: The resource.
        :param new_name: Its new name.
        :raises SmarterListActionRefusedError: If the resource can't be renamed, e.g. because the name is taken.
        """
        getattr(row, "rename")(new_name=new_name)

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Rename the resource, and answer with it.

        :param user_profile: The user's profile.
        :param row: The resource.
        :param new_name: Its new name.
        :returns: The resource, as the list's rows are.
        """
        self.rename_row(row, new_name)
        self.invalidate_caches(user_profile)
        data = self.serialize(row)
        return JsonResponse(data, status=HTTPStatus.OK)


class SmarterListApiDeleteView(SmarterListApiActionView):
    """Delete a resource that the user owns."""

    verb = "deleting"
    takes_new_name = False

    def delete_row(self, row: models.Model) -> str:
        """
        Delete a resource.

        :param row: The resource.
        :returns: The message that confirms it.
        :raises SmarterListActionRefusedError: If the resource can't be deleted, e.g. because another resource uses it.
        """
        row_id = getattr(row, self.lookup_field)
        row.delete()
        message = f"{self.label} with id {row_id} deleted successfully."
        return message

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Delete the resource, and answer with a message.

        :param user_profile: The user's profile.
        :param row: The resource.
        :param new_name: Empty.
        :returns: ``{"message": "..."}``.
        """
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
