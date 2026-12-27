"""
The REST api's batch user creation, ``POST /api/v1/accounts/batch-create-users/``: add many users to an account at once.

A superuser who sets up a class or a department sends the account's number and a list of people, instead of one
request for each person.

**How it works**

1. :class:`BatchModel` validates the whole body. If any user is invalid, the response is ``400`` and nobody is
   created.
2. :meth:`BatchCreateUsersView.create_user` adds each user with
   :func:`~smarter.apps.core.account.membership.new_users.run_create_user`, which runs ``manage.py create_user``.
3. The response has one :class:`CreatedUserModel` for each user, in the request's order, with a ``status`` of
   ``success`` or ``failure``.

The users are independent of each other: one who can't be created doesn't undo the others or prevent them. The
response is therefore ``200`` even if every user failed, and a client must check each ``status``.

**Existing users**

The command updates a user whose ``username`` exists already: it replaces their email address, their name and, if the
request has one, their password, and adds them to the account. The ``status`` is ``success``, as for a new user. The
web console's Add New User page never changes an existing user. Its api is
:mod:`smarter.apps.core.account.api.web.new_users`, which runs the same command with ``keep_existing``, and which can
also check the users without saving them.

**Passwords**

A new user without a ``password`` gets a random one. Neither a response nor a log entry ever contains a password.
"""

from typing import List, Optional

from django.core.management import CommandError
from django.http import (
    HttpResponseBadRequest,
    JsonResponse,
)
from pydantic import BaseModel, EmailStr
from pydantic import ValidationError as PydanticValidationError
from rest_framework.request import Request

from smarter.apps.core.account.membership.new_users import run_create_user
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import AccountViewBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class UserFieldsModel(BaseModel):
    """
    The fields of a user that both the request and the response of a batch contain: everything but the password.

    It is the base class of ``UserModel``, a user in the request, and ``CreatedUserModel``, a user in the response.
    Keeping the password out of the shared fields guarantees that a response can't return one.

    **Fields**

    - ``username``, ``email``, ``first_name`` and ``last_name``: all required. The ``email`` must be a valid address.
    - ``is_admin``: whether the user is staff, who may use the Django admin site, and who administers the accounts to
      which they belong. The default is false.
    """

    username: str
    email: EmailStr
    first_name: str
    last_name: str
    is_admin: Optional[bool] = False


class UserModel(UserFieldsModel):
    """
    A user to create, as one item of the ``users`` of a ``BatchModel``.

    It adds the ``password`` to the fields of ``UserFieldsModel``. If the ``password`` is omitted or null, a new user
    gets a random one, and an existing user keeps their own. The password is never returned.

    A ``username`` that exists already isn't an error: that user is updated with the other fields, and joins the
    account.
    """

    password: Optional[str] = None


class BatchModel(BaseModel):
    """
    The body of ``POST /api/v1/accounts/batch-create-users/``: the users to create, and the account that they join.

    The whole body is validated before any user is created, so one invalid email address refuses the entire request
    with ``400``.

    **Fields**

    - ``account_number``: the number of an existing account, such as ``1234-5678-9012``. Every user of the batch joins
      it.
    - ``users``: the users, in the order in which they are created, and in which the response reports them.
    """

    account_number: str
    users: List[UserModel]


class CreatedUserModel(UserFieldsModel):
    """
    The outcome of creating one user of a batch: the user's own fields, and whether it succeeded.

    The response, a ``BatchCreateUsersResponseModel``, has one for each user in the request, in the same order. It has
    no password, because a response never returns one.

    **Fields**

    - ``account_number``: the number of the account in the request.
    - ``status``: ``success``, for a user who was created or updated, or ``failure``. The failure of one user doesn't
      affect the others.
    - ``error``: the reason for a failure, and null for a ``success``. Details of an unexpected error are only in
      Smarter's log.
    """

    account_number: str
    status: str
    error: Optional[str] = None


class BatchCreateUsersResponseModel(BaseModel):
    """
    The response of ``POST /api/v1/accounts/batch-create-users/``: the outcome for each user of the batch.

    ``created_users`` has one ``CreatedUserModel`` for every user in the request, in the same order. Despite its name,
    it includes the users who could not be created. The response's HTTP status is ``200`` even if some or all of them
    failed, so check the ``status`` of each.
    """

    created_users: List[CreatedUserModel]


# pylint: disable=W0613
class BatchCreateUsersView(AccountViewBase):
    """
    Create several users of an account with one request.

    Route: ``POST /api/v1/accounts/batch-create-users/``, for superusers only. :meth:`post` validates the body, a
    :class:`BatchModel`, and calls :meth:`create_user` for each user. The response is a
    :class:`BatchCreateUsersResponseModel`. ``GET``, ``PATCH`` and ``DELETE`` answer ``400`` with a message that says
    to use ``POST``.
    """

    def get(self, request: Request, *args, **kwargs) -> HttpResponseBadRequest:
        """
        Refuse ``GET``, because users are created with ``POST``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest(
            "GET method is not allowed for this endpoint. Please use POST to batch create users."
        )

    def patch(self, request: Request, *args, **kwargs) -> HttpResponseBadRequest:
        """
        Refuse ``PATCH``, because users are created with ``POST``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest(
            "PATCH method is not allowed for this endpoint. Please use POST to batch create users."
        )

    def delete(self, request: Request, *args, **kwargs) -> HttpResponseBadRequest:
        """
        Refuse ``DELETE``, because users are created with ``POST``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest(
            "DELETE method is not allowed for this endpoint. Please use POST to batch create users."
        )

    def post(self, request: Request, *args, **kwargs) -> JsonResponse | HttpResponseBadRequest:
        """
        Create the users in the request's body, one after the other, and report the outcome of each.

        For example, this body adds one user to an account:

        .. code-block:: json

           {
             "account_number": "1234-5678-9012",
             "users": [
               {
                 "username": "ada",
                 "email": "ada@example.com",
                 "first_name": "Ada",
                 "last_name": "Lovelace",
                 "is_admin": false
               }
             ]
           }

        If the user is created, the response is:

        .. code-block:: json

           {
             "created_users": [
               {
                 "username": "ada",
                 "email": "ada@example.com",
                 "first_name": "Ada",
                 "last_name": "Lovelace",
                 "is_admin": false,
                 "account_number": "1234-5678-9012",
                 "status": "success",
                 "error": null
               }
             ]
           }

        :param request: The request, whose body is a :class:`BatchModel`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`BatchCreateUsersResponseModel`, with status ``200`` even if a user could not be created;
            or ``400`` if the body is missing or invalid, in which case no user is created.
        """
        # the users in the request may have passwords, so the request data isn't logged.
        logger.debug(
            "received a batch user creation request with %d users",
            len(request.data.get("users") or []) if isinstance(request.data, dict) else 0,
        )
        if not request.data:
            return HttpResponseBadRequest("Request body is required.")
        data = request.data
        try:
            batch_data = BatchModel.model_validate(data)
        except PydanticValidationError as e:
            # the errors leave out their input values, which may be passwords.
            problems = []
            for error in e.errors(include_input=False, include_url=False):
                location = ".".join(str(part) for part in error["loc"])
                problems.append(f"{location}: {error['msg']}")
            logger.warning("the request data is not valid: %d errors", e.error_count())
            return HttpResponseBadRequest("Invalid request data: " + "; ".join(problems))

        response = BatchCreateUsersResponseModel(created_users=[])
        account_number = batch_data.account_number
        i = 0
        for user in batch_data.users:
            i += 1
            logger.debug(
                "Processing batch user creation for account number: %s (%d/%d) users.",
                account_number,
                i,
                len(batch_data.users),
            )
            created_user = self.create_user(user, account_number)
            response.created_users.append(created_user)

        logger.debug(
            "Batch user creation completed for account number: %s. Created %d users.",
            account_number,
            len(response.created_users),
        )
        return JsonResponse(response.model_dump())

    def create_user(self, user: UserModel, account_number: str) -> CreatedUserModel:
        """
        Create one user of the batch with the ``create_user`` management command, and return the outcome.

        A failure is reported in the outcome instead of raised, so that the rest of the batch is still created.
        Neither the outcome nor the log contains the user's password.

        :param user: The user to create.
        :param account_number: The number of the account that the user joins.
        :returns: The user's fields, without the password, with a ``status`` of ``success`` or ``failure``, and the
            ``error`` of a failure.
        """
        user_fields = user.model_dump(exclude={"password"})

        try:
            run_create_user(
                account_number=account_number,
                username=user.username,
                email=user.email,
                first_name=user.first_name,
                last_name=user.last_name,
                password=user.password,
                is_admin=bool(user.is_admin),
            )
        # create_user's refusals, e.g. an account that doesn't exist. Some of their messages
        # wrap a database error, so the response gets client_error_message()'s fixed message.
        except (CommandError,) + CLIENT_ERROR_TYPES as e:
            logger.warning(
                "could not create user %s for account %s: %s",
                mask_email(user.email),
                account_number,
                type(e).__name__,
            )
            message = client_error_message(e, "The user could not be created.")
            return CreatedUserModel(**user_fields, account_number=account_number, status="failure", error=message)
        # pylint: disable=broad-except
        except Exception:
            logger.error(
                "could not create user %s for account %s",
                mask_email(user.email),
                account_number,
                exc_info=True,
            )
            return CreatedUserModel(
                **user_fields,
                account_number=account_number,
                status="failure",
                error="An unknown error occurred while creating the user.",
            )

        return CreatedUserModel(**user_fields, account_number=account_number, status="success")
