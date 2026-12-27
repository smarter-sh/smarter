# pylint: disable=W0707,W0718,W0613
"""
The REST api's users, under ``/api/v1/accounts/users/``: list, read, create, update and delete them.

A user is a person or a program that signs in to Smarter. A user belongs to an account through a
:class:`~smarter.apps.core.account.models.UserProfile`, so creating a user here also creates a profile, in the account
of the caller, and deleting a user deletes their profiles in every account.

**What it provides**

- :class:`UserListView` serves ``/api/v1/accounts/users/``.
- :class:`UserView` serves ``/api/v1/accounts/users/<user_id>/``, and delegates each HTTP method to a function:
  :func:`get_user`, :func:`create_user`, :func:`update_user` or :func:`delete_user`.
- :func:`eval_permissions` decides whether the caller may change a given user.

**Rules**

- The views admit only superusers, and refuse anyone else with ``403``. The functions also implement narrower rules
  for staff and ordinary users, which take effect only when a function is called directly, as the tests do.
- A request body can set only the fields in :data:`USER_CREATE_FIELDS` and :data:`USER_UPDATE_FIELDS`. It can't, for
  example, make someone a superuser, or replace a password hash.
- Request bodies are never logged, because they may contain a password.

The bodies of the ``GET`` responses are :class:`~smarter.apps.core.account.contract.models.AccountApiUserDetail`
models. To create many users at once, see :mod:`smarter.apps.core.account.api.v1.views.batch_create_users`.
"""

from http import HTTPStatus
from typing import Optional, Union

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponseRedirect, JsonResponse
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.account.contract.models import AccountApiUserDetail
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.serializers import UserSerializer
from smarter.apps.core.platform.signals import api_request_completed
from smarter.common.utils import is_authenticated_request, smarter_build_absolute_uri
from smarter.lib import json, logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    REQUEST_DATA_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .base import AccountListViewBase, AccountViewBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

#: The fields of a new user that the request body may set.
USER_CREATE_FIELDS = ("username", "password", "email", "first_name", "last_name")
#: The fields of a user that the request body may update.
USER_UPDATE_FIELDS = ("username", "email", "first_name", "last_name", "is_active")

# -----------------------------------------------------------------------
# handlers for users
# -----------------------------------------------------------------------


def validate_request_body(request: Request):
    """
    Check that the request's body is a JSON object with a ``username`` and a ``password``.

    :param request: The request.
    :returns: None if the body is valid; otherwise a ``400`` :class:`~django.http.JsonResponse` with the reason, or a
        ``500`` one for an unexpected error.
    """
    # do a cursory check of the request data. The body has the new user's password, so it isn't logged.
    logger.debug("request body of %d bytes", len(request.body))
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValidationError(
                f"Invalid request data. Was expecting a dictionary but received {type(request.data) if hasattr(request, 'data') else 'unknown'}."
            )
        if "username" not in data:
            raise ValidationError("Invalid request data. Missing 'username' field.")
        if "password" not in data:
            raise ValidationError("Invalid request data. Missing 'password' field.")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON format in request body."}, status=HTTPStatus.BAD_REQUEST.value)
    except REQUEST_DATA_ERROR_TYPES as e:
        message = client_error_message(e, "The request data is not valid.")
        return JsonResponse(
            {"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST.value
        )
    # pylint: disable=broad-except
    except Exception:
        logger.error("failed", exc_info=True)
        return JsonResponse(
            {"error": "An unknown error occurred while reading the request."},
            status=HTTPStatus.INTERNAL_SERVER_ERROR.value,
        )
    return None


def get_working_account(user: object) -> Account:
    """
    Return the account that a user works in.

    A user can belong to several accounts. They work in the one that they chose in the web console, or else in that of
    their newest profile. See :meth:`UserProfile.get_cached_object()
    <smarter.apps.core.account.models.UserProfile.get_cached_object>`.

    :param user: The user of a request.
    :returns: The account.
    :raises UserProfile.DoesNotExist: If the user has no profile, or isn't a ``User``, e.g. an anonymous one.
    """
    if not isinstance(user, User):
        raise UserProfile.DoesNotExist("The user is not signed in.")
    user_profile = UserProfile.get_cached_object(user=user)
    return user_profile.account


def get_profile_for_operation(request_user: object, user: User) -> Optional[UserProfile]:
    """
    Return the profile of a user whom someone wants to change or delete.

    A user has one profile per account that they belong to. The one in the account that ``request_user`` works in takes
    precedence, because :func:`eval_permissions` compares the two accounts.

    :param request_user: The user who makes the request.
    :param user: The user to change or delete.
    :returns: The profile in the account of ``request_user``, else the user's newest one, or None if they have none.
    """
    user_profiles = UserProfile.objects.filter(user=user).order_by("-pk")
    try:
        request_user_account = get_working_account(request_user)
    except UserProfile.DoesNotExist:
        return user_profiles.first()
    shared_profile = user_profiles.filter(account=request_user_account).first()
    if shared_profile is not None:
        return shared_profile
    return user_profiles.first()


def eval_permissions(request, user_to_update: User, user_to_update_profile: Optional[UserProfile] = None):
    """
    Check that the request's user may change or delete a given user.

    A superuser may change anyone. Any other user needs a user profile, and may change only users of their own
    account: the one that they work in, if they belong to several. One who isn't staff may change only themselves.

    :param request: The request.
    :param user_to_update: The user to change or delete.
    :param user_to_update_profile: The profile of ``user_to_update``, or None if they have none. The account isn't
        compared without one.
    :returns: None if the request's user may do it, or a ``401`` :class:`~django.http.JsonResponse`.
    """
    logger.debug("request: %s", request)
    user = get_resolved_user(request.user)
    if user is None or not getattr(user, "is_authenticated", False):
        return JsonResponse({"error": "User not found"}, status=HTTPStatus.UNAUTHORIZED.value)
    if not user.is_superuser:
        # if the user is not a superuser then they need to have a UserProfile
        try:
            request_user_account = get_working_account(user)
        except UserProfile.DoesNotExist:
            return JsonResponse(
                {"error": "You are not authorized to modify Smarter user accounts."},
                status=HTTPStatus.UNAUTHORIZED.value,
            )

        # if the user is not a superuser then at most they can update users within their own account
        if user_to_update_profile and user_to_update_profile.account != request_user_account:
            return JsonResponse(
                {"error": "You are not authorized to modify this user account."}, status=HTTPStatus.UNAUTHORIZED.value
            )

        # if the user is neither a superuser nor a staff member then they can only update their own account
        if not request.user.is_staff and user_to_update != request.user:
            return JsonResponse(
                {"error": "You are not authorized to modify this user account."}, status=HTTPStatus.UNAUTHORIZED.value
            )
    return None


def get_user_for_operation(request, user_id: int) -> tuple[User, UserProfile] | JsonResponse:
    """
    Return a user and their profile, by the user's id.

    :param request: The request, whose user must be a :class:`~smarter.apps.core.account.models.User`.
    :param user_id: The user's id.
    :returns: The user and their profile; a ``401`` response if the request's user isn't a ``User``; or a ``400``
        response if the user or their profile doesn't exist.
    """

    if not isinstance(request.user, User):
        return JsonResponse({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED.value)

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return JsonResponse({"error": "User not found"}, status=HTTPStatus.BAD_REQUEST.value)

    user_profile = get_profile_for_operation(request.user, user)
    if user_profile is None:
        return JsonResponse({"error": "User profile not found"}, status=HTTPStatus.BAD_REQUEST.value)

    logger.debug("user: %s", user)
    return user, user_profile


def user_response(user) -> Response:
    """
    Return the response that represents a user.

    :param user: The user, a :class:`~smarter.apps.core.account.models.User`.
    :returns: An :class:`~smarter.apps.core.account.contract.models.AccountApiUserDetail`, as JSON.
    """
    return Response(AccountApiUserDetail.from_model(user).model_dump(mode="json"), status=HTTPStatus.OK.value)


# pylint: disable=too-many-return-statements
def get_user(request, user_id: Optional[int] = None):
    """
    Return a user as JSON, by id.

    A superuser may read any user, a staff user the users of their own account, and anyone else only themselves.

    :param request: The request.
    :param user_id: The user's id, or None for the request's own user.
    :returns: The user, as an :class:`~smarter.apps.core.account.contract.models.AccountApiUserDetail`; ``404`` if a
        superuser or staff user names one that doesn't exist or isn't in their account; or ``401`` if the request's
        user can't be resolved or may not read another user.
    """
    logger.debug("user_id: %s, request: %s", user_id, request)
    if user_id is None:
        logger.debug("returning current user: %s", request.user)
        return user_response(request.user)

    request_user = get_resolved_user(request.user)
    if request_user is None:
        logger.debug("user not found for request: %s", request)
        return JsonResponse({"detail": "User not found"}, status=HTTPStatus.UNAUTHORIZED.value)
    # if the user is a superuser, they can get any user
    if request_user.is_superuser:
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            logger.debug("user not found for id: %s", user_id)
            return JsonResponse({"detail": "User not found"}, status=HTTPStatus.NOT_FOUND.value)
        logger.debug("returning user for id %s: %s", user_id, user)
        return user_response(user)

    # if the user is a staff member, they can get users within their own account
    if request_user.is_staff:
        try:
            account = get_working_account(request_user)
            user = UserProfile.objects.get(account=account, user_id=user_id).user
        except (UserProfile.DoesNotExist, User.DoesNotExist):
            logger.debug("user not found for id: %s", user_id)
            return JsonResponse({"detail": "User not found"}, status=HTTPStatus.NOT_FOUND.value)
        return user_response(user)

    # mere mortals can only get their own account
    if user_id != request.user.id:
        logger.debug("unauthorized access attempt for user id: %s", user_id)
        return JsonResponse({"detail": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED.value)

    logger.debug("returning current user: %s", request.user)
    return user_response(request.user)


def create_user(request: Request):
    """
    Create a user, and their profile in the caller's account, from the JSON object in the request's body.

    Only the fields in :data:`USER_CREATE_FIELDS` are read. Both rows are saved in one transaction.

    :param request: The request, whose body needs at least a ``username`` and a ``password``.
    :returns: A redirect to the request's path followed by the new user's id; ``401`` if the caller is neither staff
        nor a superuser, or belongs to no account; ``400`` for an invalid body, or a username that is taken; or
        ``500`` for an unexpected error.
    """
    logger.debug("request: %s", request)
    data: SmarterDictType

    user = get_resolved_user(request.user)
    if user is None:
        logger.debug("user not found for request: %s", request)
        return JsonResponse({"error": "User not found"}, status=HTTPStatus.UNAUTHORIZED.value)
    if not user.is_superuser and not user.is_staff:
        logger.debug("unauthorized access attempt for user: %s", user)
        return JsonResponse({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED.value)

    invalid = validate_request_body(request)
    if invalid:
        return invalid
    data = json.loads(request.body)
    # only these fields: the request body must not set e.g. is_superuser or is_staff.
    data = {key: value for key, value in data.items() if key in USER_CREATE_FIELDS}

    # the new user will be associated with the account of the current user
    try:
        account = get_working_account(user)
    except UserProfile.DoesNotExist:
        logger.debug("user profile not found for user: %s", user)
        return JsonResponse({"error": "User is not associated with any account."}, status=HTTPStatus.UNAUTHORIZED.value)

    try:
        with transaction.atomic():
            user = User.objects.create_user(**data)
            UserProfile.objects.create(name=user.username, user=user, account=account)
    except REQUEST_DATA_ERROR_TYPES as e:
        logger.warning("could not create the user: %s", type(e).__name__)
        message = client_error_message(e, "The request data is not valid.")
        return JsonResponse(
            {"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST.value
        )
    # pylint: disable=broad-except
    except Exception:
        logger.error("failed", exc_info=True)
        return JsonResponse(
            {"error": "An unknown error occurred while creating the user."},
            status=HTTPStatus.INTERNAL_SERVER_ERROR.value,
        )

    logger.debug("user created successfully: %s", user)
    return HttpResponseRedirect(request.path_info + str(user.id) + "/")  # type: ignore[return-value]


def update_user(request: Request, user_id: int):
    """
    Update a user from the JSON object in the request's body.

    Only the fields in :data:`USER_UPDATE_FIELDS` are changed, so this function can't change a password or a role. The
    caller needs the permissions that :func:`eval_permissions` checks.

    :param request: The request, whose body contains the fields to change.
    :param user_id: The user's id.
    :returns: A redirect to the user's URL; ``400`` for an invalid body, a refused value, or a user who doesn't exist;
        ``401`` if the caller may not change the user; or ``500`` for an unexpected error.
    """
    logger.debug("user_id: %s, request: %s", user_id, request)

    # an error is a JsonResponse, not the dict of fields to change.
    parsed_body = _parse_update_body(request)
    if isinstance(parsed_body, JsonResponse):
        return parsed_body
    data: SmarterDictType = parsed_body

    # an error is a single JsonResponse, not a (user, user_profile) tuple.
    result = get_user_for_operation(request, user_id)
    if isinstance(result, JsonResponse):
        return result
    user_to_update, user_to_update_profile = result

    if not isinstance(user_to_update, User):
        logger.debug("user not found for request: %s", request)
        return JsonResponse({"error": "User not found"}, status=HTTPStatus.BAD_REQUEST.value)
    if not isinstance(user_to_update_profile, UserProfile):
        logger.debug("user profile not found for user: %s", user_to_update)
        return JsonResponse({"error": "User profile not found"}, status=HTTPStatus.BAD_REQUEST.value)
    forbidden = eval_permissions(request, user_to_update, user_to_update_profile)
    if forbidden:
        return forbidden

    error_response = _save_user_update(user_to_update, data)
    if error_response:
        return error_response

    return HttpResponseRedirect(request.path_info)


def _parse_update_body(request: Request) -> Union[SmarterDictType, JsonResponse]:
    """
    Parse the JSON object of fields to change from the body of an update request.

    An update is partial, so the body needn't have the username and password that :func:`validate_request_body`
    requires.

    :param request: The request.
    :returns: The fields, or a ``400`` :class:`~django.http.JsonResponse` if the body isn't a JSON object.
    """
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        # the body may have a password, so it isn't logged.
        logger.debug(
            "invalid JSON format in a request body of %d bytes",
            len(request.body),
        )
        return JsonResponse({"error": "Invalid JSON format in request body."}, status=HTTPStatus.BAD_REQUEST.value)
    if not isinstance(data, dict):
        return JsonResponse(
            {"error": "Invalid request data. Was expecting a dictionary."}, status=HTTPStatus.BAD_REQUEST.value
        )
    return data


def _save_user_update(user_to_update: User, data: SmarterDictType) -> Optional[JsonResponse]:
    """
    Set a user's fields from the body of an update request, and save the user.

    :param user_to_update: The user to change.
    :param data: The fields to change. Keys that aren't in :data:`USER_UPDATE_FIELDS` are ignored.
    :returns: None on success; a ``400`` :class:`~django.http.JsonResponse` for a refused value; or a ``500`` one for
        an unexpected error.
    """
    try:
        for key, value in data.items():
            # only these fields: the request body must not set e.g. is_superuser, or the password hash.
            if key in USER_UPDATE_FIELDS:
                setattr(user_to_update, key, value)
        user_to_update.save()
        logger.debug("user updated successfully: %s", user_to_update)
    except CLIENT_ERROR_TYPES as e:
        logger.warning("could not update the user: %s", type(e).__name__)
        message = client_error_message(e, "The request data is not valid.")
        return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST.value)
    # pylint: disable=broad-except
    except Exception:
        logger.error("failed", exc_info=True)
        return JsonResponse(
            {"error": "An unknown error occurred while updating the user."},
            status=HTTPStatus.INTERNAL_SERVER_ERROR.value,
        )
    return None


def delete_user(request: Request, user_id: Optional[int] = None):
    """
    Delete a user and their profiles in every account, in one transaction.

    The caller needs the permissions that :func:`eval_permissions` checks.

    :param request: The request.
    :param user_id: The user's id, or None for the request's own user.
    :returns: A redirect to the list's URL; ``404`` if the user doesn't exist; ``401`` if the caller is anonymous or
        may not delete the user; ``400`` if the deletion is refused, for example because a protected row refers to the
        user; or ``500`` for an unexpected error.
    """
    logger.debug("user_id: %s, request: %s", user_id, request)
    user: Union[User, AnonymousUser]
    try:
        if user_id:
            user = User.objects.get(id=user_id)
        else:
            user = request.user
    except User.DoesNotExist:
        logger.debug("user not found for request: %s", request)
        return JsonResponse({"error": "User not found"}, status=HTTPStatus.NOT_FOUND.value)

    if not isinstance(user, User):
        # an anonymous request user, which eval_permissions() would refuse as well.
        return JsonResponse({"error": "User not found"}, status=HTTPStatus.UNAUTHORIZED.value)

    user_profile = get_profile_for_operation(request.user, user)
    forbidden = eval_permissions(request, user, user_profile)
    if forbidden:
        return forbidden

    try:
        with transaction.atomic():
            for profile_to_delete in UserProfile.objects.filter(user=user):
                profile_to_delete.delete()
            user.delete()
            logger.debug("user deleted successfully: %s", user)
    except CLIENT_ERROR_TYPES as e:
        logger.warning("refused: %s", type(e).__name__)
        message = client_error_message(e, "The user could not be deleted.")
        return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST.value)
    # pylint: disable=broad-except
    except Exception:
        logger.error("failed", exc_info=True)
        return JsonResponse(
            {"error": "An unknown error occurred while deleting the user."},
            status=HTTPStatus.INTERNAL_SERVER_ERROR.value,
        )

    plugins_path = request.path_info.rsplit("/", 2)[0]

    return HttpResponseRedirect(plugins_path)


class UserView(AccountViewBase):
    """
    Read, create, update or delete one user.

    Route: ``/api/v1/accounts/users/<user_id>/``, for superusers only. Each method calls the function of this module
    that does the work: :func:`get_user`, :func:`create_user`, :func:`update_user` or :func:`delete_user`. It then
    sends the ``api_request_completed`` signal, which the base class sends as well when it finalizes the response.

    :meth:`post` creates a user in the caller's own account, and ignores the id in the URL.
    """

    def get(self, request, user_id: int):
        """
        Return a user as JSON, and send ``api_request_completed``.

        :param request: The request.
        :param user_id: The user's id.
        :returns: The response of :func:`get_user`.
        """
        response = get_user(request, user_id)
        api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
        return response

    def post(self, request, user_id: Optional[int] = None):
        """
        Create a user from the request's body, and send ``api_request_completed``.

        :param request: The request.
        :param user_id: The id in the URL, which is ignored.
        :returns: The response of :func:`create_user`.
        """
        response = create_user(request)
        api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
        return response

    def patch(self, request, user_id: int):
        """
        Update a user from the request's body, and send ``api_request_completed``.

        :param request: The request.
        :param user_id: The user's id.
        :returns: The response of :func:`update_user`.
        """
        response = update_user(request, user_id)
        api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
        return response

    def delete(self, request, user_id):
        """
        Delete a user, and send ``api_request_completed``.

        :param request: The request.
        :param user_id: The user's id.
        :returns: The response of :func:`delete_user`.
        """
        response = delete_user(request, user_id)
        api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
        return response

    def handle_exception(self, exc):
        """
        Convert an ``Http404`` into a JSON ``404`` response, and pass any other exception to DRF.

        An exception other than ``Http404`` is logged at ERROR first.

        :param exc: The exception that the view raised.
        :returns: The response.
        """
        if isinstance(exc, Http404):
            logger.debug("Http404: %s", exc)
            return Response({"detail": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        logger.error("unhandled exception: %s", exc)
        return super().handle_exception(exc)


class UserListView(AccountListViewBase):
    """
    List the users.

    Route: ``/api/v1/accounts/users/``, for superusers only. The response is a JSON list of
    :class:`~smarter.apps.core.account.contract.models.AccountApiUserDetail` models. It covers every user on the
    platform, and isn't paginated.

    ``POST`` returns the same list as ``GET``. It doesn't create a user: see :class:`UserView`.
    """

    serializer_class = UserSerializer

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Set up the view as the base class does, then log the request's URL and user at DEBUG.

        :param request: Django's request.
        :param args: Passed to the base class.
        :param kwargs: Passed to the base class.
        """
        super().setup(request, *args, **kwargs)
        logger.debug(
            "request: %s, user: %s, user_profile: %s is_authenticated: %s",
            smarter_build_absolute_uri(self.request),
            self.request.user,
            self.user_profile,
            is_authenticated_request(self.request),
        )

    def get_queryset(self):
        """
        Return every user for a superuser, or the users of the caller's accounts for anyone else.

        :returns: The users; or a ``401`` or ``404`` :class:`~rest_framework.response.Response` if the caller can't be
            resolved, which :meth:`get_list` returns as it is.
        """
        logger.debug("request: %s", self.request)
        user = get_resolved_user(self.request.user)
        if user is None:
            logger.debug("user not found for request: %s", self.request)
            return Response({"error": "User not found"}, status=HTTPStatus.UNAUTHORIZED.value)
        if user.is_superuser:
            logger.debug("user is superuser: %s", user)
            return User.objects.all()

        try:
            accounts = UserProfile.objects.filter(user=self.request.user).values("account")
            account_users = UserProfile.objects.filter(account__in=accounts).values_list("user", flat=True)
            logger.debug(
                "account users for %s: %s",
                user,
                list(account_users),
            )
            return User.objects.filter(id__in=account_users)
        except UserProfile.DoesNotExist:
            logger.debug("user profile not found for user: %s", user)
            return Response({"error": "User not found"}, status=HTTPStatus.NOT_FOUND.value)

    def get_list(self, request: Request):
        """
        Return the users that the caller may read, as JSON.

        :param request: The request.
        :returns: A list of :class:`~smarter.apps.core.account.contract.models.AccountApiUserDetail` models, or the
            error response of :meth:`get_queryset`.
        """
        logger.debug("request: %s", request)
        queryset = self.get_queryset()
        if isinstance(queryset, Response):
            return queryset
        users = [AccountApiUserDetail.from_model(user).model_dump(mode="json") for user in queryset]
        return Response(users, status=HTTPStatus.OK.value)

    def get(self, request: Request, *args, **kwargs):
        """
        Return the list of users.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response of :meth:`get_list`.
        """
        logger.debug("request: %s", request)
        return self.get_list(request)

    def post(self, request, *args, **kwargs):
        """
        Return the list of users, exactly as :meth:`get` does.

        The request's body is ignored.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response of :meth:`get_list`.
        """
        logger.debug("request: %s", request)
        return self.get_list(request)
