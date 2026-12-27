# pylint: disable=W0707,W0718
"""
The REST api's accounts, under ``/api/v1/accounts/``: list, read, create, update and delete them.

An :class:`~smarter.apps.core.account.models.Account` is a container for users who belong together: a company, a
functional area such as Finance, a class section, or any other organizational unit. Its ``company_name`` is the name
of whatever it stands for. These views let a superuser administer accounts from a script. Everyone else is refused
with ``403``, by the base classes in :mod:`smarter.apps.core.account.api.v1.views.base`.

- :class:`AccountListView` serves ``GET /api/v1/accounts/``.
- :class:`AccountView` serves ``GET``, ``POST``, ``PATCH`` and ``DELETE`` at ``/api/v1/accounts/<account_id>/``.

The bodies of the ``GET`` responses are :class:`~smarter.apps.core.account.contract.models.AccountApiAccountDetail`
models. A successful ``POST``, ``PATCH`` or ``DELETE`` is answered with a redirect.

The web console's Account page doesn't use these views. Its api, which also lets staff users change some accounts, and
which validates each field, is :mod:`smarter.apps.core.account.api.web.account_editor`.
"""

from http import HTTPStatus
from typing import Optional

from django.http import (
    HttpResponseBadRequest,
    HttpResponseNotFound,
    HttpResponseRedirect,
    HttpResponseServerError,
)
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.account.contract.models import AccountApiAccountDetail
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.common.utils import to_snake_case
from smarter.lib import json, logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    REQUEST_DATA_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .base import AccountListViewBase, AccountViewBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class AccountView(AccountViewBase):
    """
    Read, create, update or delete one account.

    Route: ``/api/v1/accounts/<account_id>/``, for superusers only. :meth:`get` returns an
    :class:`~smarter.apps.core.account.contract.models.AccountApiAccountDetail`. The other methods redirect after they
    succeed, and answer ``400`` with a message for a request that they refuse, or ``500`` for an unexpected error,
    which is logged.

    :meth:`post` and :meth:`patch` set the model's fields directly from the JSON body.
    """

    def get(self, request: Request, account_id: int):
        """
        Return an account as JSON.

        The base class refuses anyone who isn't a superuser before this method runs. If called for another user, it
        would return the account of the user's own profile, whatever the id.

        :param request: The request.
        :param account_id: The account's id.
        :returns: The account, as an :class:`~smarter.apps.core.account.contract.models.AccountApiAccountDetail`.
        :raises Http404: If the account doesn't exist.
        :raises PermissionDenied: If the user isn't a superuser and has no user profile.
        """
        logger.debug("called with account_id: %s", account_id)
        if account_id and request.user.is_superuser:  # type: ignore
            account = get_object_or_404(Account, pk=account_id)
        else:
            if not isinstance(self.user_profile, UserProfile):
                raise PermissionDenied("User profile not found")
            account = self.user_profile.account
        return Response(AccountApiAccountDetail.from_model(account).model_dump(mode="json"), status=HTTPStatus.OK)

    # pylint: disable=W0613
    def post(self, request: Request, account_id: Optional[int] = None):
        """
        Create an account from the JSON object in the request's body.

        The account's ``name`` is converted to snake case. Without a ``name``, it is made from the ``account_number``.

        :param request: The request, whose body contains the account's fields.
        :param account_id: The id in the URL, which is ignored.
        :returns: A redirect to the request's path followed by the new account's id; ``400`` if the body isn't a JSON
            object or the account can't be created; or ``500`` for an unexpected error.
        """
        logger.debug("called with data: %s", request.data)
        try:
            data = request.data
            if not isinstance(data, dict):
                raise json.JSONDecodeError(
                    f"Expected a JSON dict in request body but received {type(data)}", doc=str(data), pos=0
                )
            logger.debug("parsed JSON data: %s", data)
        except json.JSONDecodeError as e:
            logger.error("JSON decode error: %s", str(e))
            return HttpResponseBadRequest(f"Invalid JSON data: {str(e)}")

        try:
            name = data.get("name", data.get("account_number", "company_name")) or "Default_Account_Name"
            data["name"] = to_snake_case(name)
            account = Account.objects.create(**data)
        except REQUEST_DATA_ERROR_TYPES as e:
            logger.warning("could not create the account: %s", type(e).__name__)
            message = client_error_message(e, "The Account could not be created.")
            return HttpResponseBadRequest(f"Invalid request data: {message}")
        # pylint: disable=broad-except
        except Exception:
            logger.error("error creating account", exc_info=True)
            return HttpResponseServerError("An unknown error occurred while creating the Account.")

        return HttpResponseRedirect(request.path_info + str(account.id) + "/")  # type: ignore

    def patch(self, request: Request, account_id: int):
        """
        Update an account's fields from the JSON object in the request's body, and save it.

        Keys that aren't attributes of the account are ignored.

        :param request: The request, whose body contains the fields to change.
        :param account_id: The account's id.
        :returns: A redirect to the account's URL; ``404`` if the account doesn't exist; ``400`` if the body isn't a
            JSON object or a value is refused; or ``500`` for an unexpected error.
        """
        logger.debug("called for account_id: %s", account_id)
        account: Account

        if not isinstance(request.data, dict):
            return HttpResponseBadRequest(
                f"Invalid request data. Expected a JSON dict in request body but received {type(request.data)}"
            )

        try:
            account = Account.get_cached_object(pk=account_id)
            if not isinstance(account, Account):
                raise Account.DoesNotExist(f"Account with id {account_id} does not exist.")
            logger.debug("retrieved account: %s", account)
        except Account.DoesNotExist:
            logger.debug("account with id %s not found", account_id)
            return HttpResponseNotFound("Account not found")

        # the body was parsed, and found to be a dict, above.
        data: SmarterDictType = request.data
        logger.debug("received data: %s", data)

        try:
            for key, value in data.items():
                if hasattr(account, key):
                    setattr(account, key, value)
            account.save()  # type: ignore
            logger.debug("updated account: %s", account)
        except CLIENT_ERROR_TYPES as e:
            logger.warning("could not update the account: %s", type(e).__name__)
            message = client_error_message(e, "The Account could not be updated.")
            return HttpResponseBadRequest(message)
        # pylint: disable=broad-except
        except Exception:
            logger.error("internal error updating account", exc_info=True)
            return HttpResponseServerError("An unknown error occurred while updating the Account.")

        return HttpResponseRedirect(request.path_info)

    def delete(self, request, account_id: int):
        """
        Delete an account.

        :param request: The request.
        :param account_id: The account's id.
        :returns: A redirect to ``/``; ``400`` if the account can't be deleted, for example because a protected row
            refers to it; or ``500`` for an unexpected error.
        :raises Http404: If the account doesn't exist.
        """
        logger.debug("called with account_id: %s", account_id)
        account: Account
        account = get_object_or_404(Account, pk=account_id)
        logger.debug("retrieved account: %s", account)

        try:
            account.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", type(e).__name__)
            message = client_error_message(e, "The Account could not be deleted.")
            return HttpResponseBadRequest(message)
        # pylint: disable=broad-except
        except Exception:
            logger.error("internal error deleting account", exc_info=True)
            return HttpResponseServerError("An unknown error occurred while deleting the Account.")

        return HttpResponseRedirect("/")


class AccountListView(ContractListMixin, AccountListViewBase):
    """
    List every account on the platform.

    Route: ``GET /api/v1/accounts/``, for superusers only. The response is a JSON list of
    :class:`~smarter.apps.core.account.contract.models.AccountApiAccountDetail` models, which
    :class:`~smarter.apps.core.platform.api.contract.ContractListMixin` builds from the rows of :meth:`get_queryset`.
    The list isn't paginated.
    """

    contract_model = AccountApiAccountDetail

    def get_queryset(self):
        """
        Return every account for a superuser, and none for anyone else.

        :returns: The accounts.
        """
        logger.debug("called")
        if self.is_superuser():
            return Account.objects.all()
        return Account.objects.none()
