# pylint: disable=W0707,W0718
"""
The REST api's account contacts, under ``/api/v1/accounts/contacts/``: list, read and delete them.

An :class:`~smarter.apps.core.account.models.AccountContact` is a person to whom an account's emails are sent, such as
the welcome email. Smarter creates a contact for each user who joins an account, so this api creates and updates none:
``PATCH`` is refused with ``400``.

- :class:`AccountContactListView` serves ``GET /api/v1/accounts/contacts/``.
- :class:`AccountContactView` serves ``/api/v1/accounts/contacts/<account_contact_id>/``.

:func:`readable_contacts` decides which contacts a request may read and delete. The views' base classes refuse anyone
who isn't a superuser with ``403``, so in practice the views cover the contacts of every account.
"""

from http import HTTPStatus
from typing import Optional

from django.db import transaction
from django.db.models import QuerySet
from django.http import (
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from rest_framework.request import Request

from smarter.apps.core.account.contract.models import AccountApiContact
from smarter.apps.core.account.models import AccountContact, UserProfile
from smarter.apps.core.account.serializers import AccountContactSerializer
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import AccountListViewBase, AccountViewBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


def readable_contacts(request: Optional[Request], user_profile: Optional[UserProfile]) -> QuerySet[AccountContact]:
    """
    Return the account contacts that the request's user may read and delete.

    A superuser may read every contact. Anyone else may read only those of their own account, though the views' base
    classes currently admit only superusers.

    :param request: The request, or None.
    :param user_profile: The profile of the request's user, or None if the user has none.
    :returns: The contacts, by id. Empty without a request, for an anonymous user, and for a user without a profile
        who isn't a superuser.
    """
    if request is None:
        return AccountContact.objects.none()
    user = request.user
    if not user.is_authenticated:
        return AccountContact.objects.none()
    contacts = AccountContact.objects.select_related("account").order_by("pk")
    if user.is_superuser:
        return contacts
    if user_profile is None:
        return AccountContact.objects.none()
    account_contacts = contacts.filter(account=user_profile.account)
    return account_contacts


# pylint: disable=W0613
class AccountContactView(AccountViewBase):
    """
    Read or delete one account contact.

    Route: ``/api/v1/accounts/contacts/<account_contact_id>/``, for superusers only. :meth:`get` returns an
    :class:`~smarter.apps.core.account.contract.models.AccountApiContact`. :meth:`patch` answers ``400``, because
    contacts follow the users of the account.

    :meth:`delete` removes two contacts, not one: the contact in the URL, and the contact that the caller has in the
    same account.
    """

    serializer_class = AccountContactSerializer
    account_contact: AccountContact

    def get(self, request: Request, account_contact_id: int):
        """
        Return an account contact as JSON.

        :param request: The request.
        :param account_contact_id: The contact's id.
        :returns: The contact, as an :class:`~smarter.apps.core.account.contract.models.AccountApiContact`.
        :raises Http404: If the contact doesn't exist, or the user may not read it.
        """
        contacts = readable_contacts(request, self.user_profile)
        self.account_contact = get_object_or_404(contacts, pk=account_contact_id)
        return JsonResponse(AccountApiContact.from_model(self.account_contact).model_dump(mode="json"))

    def post(self, request: Request):
        """
        Refuse to create an account contact, which this endpoint doesn't support.

        :param request: The request.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest()

    def patch(self, request: Request, account_contact_id: Optional[int] = None):
        """
        Refuse to update an account contact, which this endpoint doesn't support.

        :param request: The request.
        :param account_contact_id: The id in the URL, which is ignored.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest()

    def delete(self, request, account_contact_id: int):
        """
        Delete an account contact, and the caller's own contact in the same account, in one transaction.

        The caller's own contact is the one in the same account that has the caller's email address. If there is none,
        nothing is deleted.

        :param request: The request.
        :param account_contact_id: The contact's id.
        :returns: A redirect to the list's URL; ``404`` if the caller has no contact in the account; ``400`` if the
            database or a business rule refuses the deletion; or ``500`` for an unexpected error.
        :raises Http404: If the contact doesn't exist, or the user may not read it.
        """
        contacts = readable_contacts(request, self.user_profile)
        self.account_contact = get_object_or_404(contacts, pk=account_contact_id)
        user_email = getattr(request.user, "email", None)

        try:
            with transaction.atomic():
                user_contact = AccountContact.objects.filter(
                    account=self.account_contact.account, email=user_email
                ).first()
                if user_contact is None:
                    return JsonResponse(
                        {"error": "The request user has no AccountContact in this account."},
                        status=HTTPStatus.NOT_FOUND,
                    )
                # delete() clears the pk, so compare the rows first.
                same_contact = user_contact.pk == self.account_contact.pk
                self.account_contact.delete()
                if not same_contact:
                    user_contact.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the AccountContact."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        plugins_path = request.path_info.rsplit("/", 2)[0]
        return HttpResponseRedirect(plugins_path)


class AccountContactListView(ContractListMixin, AccountListViewBase):
    """
    List the account contacts.

    Route: ``GET /api/v1/accounts/contacts/``, for superusers only. The response is a JSON list of
    :class:`~smarter.apps.core.account.contract.models.AccountApiContact` models, which
    :class:`~smarter.apps.core.platform.api.contract.ContractListMixin` builds from the rows of :meth:`get_queryset`.
    The list covers every account, and isn't paginated.
    """

    serializer_class = AccountContactSerializer
    contract_model = AccountApiContact

    def get_queryset(self):
        """
        Return the contacts that the request's user may read: see :func:`readable_contacts`.

        :returns: The contacts, by id.
        """
        contacts = readable_contacts(self.request, self.user_profile)
        return contacts
