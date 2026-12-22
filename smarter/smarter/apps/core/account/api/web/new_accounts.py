"""
The Add New Account page's api, under the console's account api, ``/api/web/account/new-accounts/``.

- ``GET new-accounts/``: the choices on the page: the countries, time zones and currencies. The page finds the accounts
  that a new one may be put under as the user types, with :mod:`smarter.apps.core.account.api.web.administered_accounts`.
- ``POST new-accounts/``: check, or create, up to :data:`MAX_NEW_ACCOUNTS` accounts. With ``dryRun``, nothing is
  saved: each result says whether the account can be created.

Only a staff user or a superuser may call it, as for the Add New User page (:mod:`smarter.apps.core.account.api.web.new_users`).
It never changes an existing account: one whose company name or account number is taken is refused. Each account is
created by ``manage.py create_account``, in a transaction of its own, so one that is refused doesn't stop the others.

An account's ``parent`` and ``shareScope`` decide who reads whose resources, so they follow the rules of
:doc:`ADR-036 </adr/036-account-hierarchy>`: a user puts an account only under one that they administer, it shares only
with itself or its ancestors, and only a superuser shares one with the Smarter account, which is every account. Only a
superuser creates an account without a parent, because the owner of a top-level account is billed for its usage.

A staff user joins each account that they create, as its administrator, because staff may only add users to accounts
that they belong to. They aren't sent its welcome email. A superuser, who administers every account, doesn't join. The
console acts as a user's newest profile until they choose one, so the request also keeps the staff user's session on
the profile that it was on.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

import zoneinfo
from http import HTTPStatus
from typing import Optional

import pycountry
from django import http
from django.conf import settings
from django.core.management import CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from pydantic import ValidationError

from smarter.apps.core.account.api.web.administered_accounts import (
    account_choice,
    accounts_to_add_to,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    NewAccount,
    NewAccountDefaults,
    NewAccountResult,
    NewAccountsOptions,
    NewAccountsRequest,
    NewAccountsResponse,
    NewUserAccount,
)
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.console.profile_selection import (
    SELECTED_USER_PROFILE_SESSION_KEY,
)
from smarter.apps.core.account.manifest.models.account.spec import SAMAccountSpecConfig
from smarter.apps.core.account.models import (
    Account,
    AccountContact,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.utils.hierarchy import ancestor_ids
from smarter.apps.core.account.utils.new_accounts import (
    ACCOUNT_DETAIL_FIELDS,
    SHARE_WITH_SELF,
    AccountConflictError,
    AccountDetailError,
    AccountDetails,
    check_account_details,
    check_account_is_new,
    run_create_account,
)
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json, logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

MAX_COMPANY_NAME_LENGTH = 255
"""The longest company name that an account may have."""

PLACEHOLDER_ACCOUNT_NUMBER = "9999-9999-9999"
"""The account number that stands for none: saving an account with it gives it a random one."""


class NewAccountRefusedError(Exception):
    """An account that can't be created, with why, in the session's language."""


def detail_error_message(error: AccountDetailError) -> str:
    """
    Say why an account's detail is refused, in the session's language.

    :param error: The error.
    :returns: The message.
    """
    if error.reason == "too_long":
        labels = {
            "phone_number": _("phone number"),
            "address1": _("address line 1"),
            "address2": _("address line 2"),
            "city": _("city"),
            "state": _("state or region"),
            "postal_code": _("postal code"),
            "country": _("country"),
            "language": _("language"),
            "timezone": _("time zone"),
            "currency": _("currency"),
        }
        return _("This value is too long: %(field)s.") % {"field": labels[error.field]}
    messages = {
        "country": _("The country isn't an ISO 3166 code, e.g. US."),
        "language": _("The language isn't a language tag, e.g. en-US."),
        "timezone": _("The time zone isn't an IANA time zone, e.g. America/New_York."),
        "currency": _("The currency isn't an ISO 4217 code, e.g. USD."),
    }
    return messages[error.field]


def account_details(new_account: NewAccount) -> AccountDetails:
    """
    Return a new account's details, as the command takes them.

    :param new_account: The new account.
    :returns: The details. An empty one is None, which leaves the model's default.
    """
    values = {}
    for name in ACCOUNT_DETAIL_FIELDS:
        values[name] = getattr(new_account, name) or None
    return AccountDetails(**values)


def find_parent(new_account: NewAccount, acting_user: User) -> Optional[Account]:
    """
    Return the account that a new one is put under.

    :param new_account: The new account.
    :param acting_user: The user who creates it, who must administer the parent.
    :returns: The parent, or None for directly under the Smarter account.
    :raises NewAccountRefusedError: If it doesn't exist or the user doesn't administer it, which read the same, or if
        there is none and the user isn't a superuser.
    """
    if new_account.parent in ("", SMARTER_ACCOUNT_NUMBER):
        if acting_user.is_superuser:
            return None
        # the owner of a top-level account is billed for its usage.
        raise NewAccountRefusedError(
            _(
                "Choose a parent account. Only a superuser can create a top-level account, whose owner is billed for its usage."
            )
        )
    # staff administer the accounts that they belong to, and a superuser every one: user_administers_account().
    parent = accounts_to_add_to(acting_user).filter(account_number=new_account.parent).first()
    if parent is None:
        message = _("The parent account %(number)s doesn't exist, or you don't administer it.")
        raise NewAccountRefusedError(message % {"number": new_account.parent})
    return parent


def check_share_scope(new_account: NewAccount, parent: Optional[Account], acting_user: User) -> None:
    """
    Check that a new account may share its resources with the accounts that it names.

    :param new_account: The new account.
    :param parent: The account that it is put under, if any.
    :param acting_user: The user who creates it.
    :raises NewAccountRefusedError: If it isn't the account itself or an ancestor, or only a superuser may.
    """
    share_scope = new_account.share_scope
    if share_scope in ("", SHARE_WITH_SELF):
        return
    if share_scope == SMARTER_ACCOUNT_NUMBER:
        if acting_user.is_superuser:
            return
        raise NewAccountRefusedError(_("Only a superuser can share an account with the whole platform."))
    if parent is not None:
        ancestors = Account.objects.filter(pk__in=ancestor_ids(parent.pk))
        if ancestors.filter(account_number=share_scope).exists():
            return
    raise NewAccountRefusedError(
        _("An account can share only with the accounts under itself, its parent, or an account above its parent.")
    )


def check_new_account(new_account: NewAccount, acting_user: User) -> None:
    """
    Check that an account can be created.

    :param new_account: The new account.
    :param acting_user: The user who creates it.
    :raises NewAccountRefusedError: If its values are invalid, or another account's.
    """
    account_number = new_account.account_number
    if not new_account.company_name:
        raise NewAccountRefusedError(_("Enter a company name."))
    if len(new_account.company_name) > MAX_COMPANY_NAME_LENGTH:
        raise NewAccountRefusedError(_("The company name is too long."))
    if account_number == PLACEHOLDER_ACCOUNT_NUMBER:
        raise NewAccountRefusedError(_("This account number is reserved. Choose another, or leave it empty."))
    if account_number and not SmarterValidator.is_valid_account_number(account_number):
        raise NewAccountRefusedError(_("Enter the account number as 1234-5678-9012, or leave it empty."))
    try:
        check_account_is_new(new_account.company_name, account_number)
    except AccountConflictError as e:
        if e.field == "account_number":
            raise NewAccountRefusedError(_("Another account has this account number.")) from e
        raise NewAccountRefusedError(_("Another account has this company name.")) from e
    try:
        check_account_details(account_details(new_account))
    except AccountDetailError as e:
        raise NewAccountRefusedError(detail_error_message(e)) from e
    parent = find_parent(new_account, acting_user)
    check_share_scope(new_account, parent, acting_user)


def join_as_administrator(user: User, account: Account) -> None:
    """
    Add the staff user who created an account to it, as its administrator, without sending them its welcome email.

    :param user: The staff user.
    :param account: The account.
    """
    newest_profile = UserProfile.objects.filter(user=user).order_by("-pk").first()
    language = newest_profile.language if newest_profile else UserProfile().language
    # a new profile adds its user to the account's contacts, which welcomes a contact who hasn't been. This is the
    # contact that it finds: see UserProfile.add_to_account_contacts().
    contact = AccountContact(
        account=account,
        email=user.email,
        first_name=user.first_name or "account",
        last_name=user.last_name or "contact",
        welcomed=True,
    )
    contact.save()
    UserProfile.objects.create(user=user, account=account, language=language, is_account_admin=True)


def create_new_account(new_account: NewAccount, acting_user: User) -> str:
    """
    Create an account, with ``manage.py create_account``, which a staff user then joins.

    :param new_account: The new account.
    :param acting_user: The user who creates it.
    :returns: Its account number.
    :raises NewAccountRefusedError: If it can't be created.
    """
    check_new_account(new_account, acting_user)
    account_number = new_account.account_number or Account.randomized_account_number()
    with transaction.atomic():
        run_create_account(
            company_name=new_account.company_name,
            account_number=account_number,
            details=account_details(new_account),
            parent=new_account.parent or None,
            share_scope=new_account.share_scope or None,
            is_active=new_account.is_active,
            use_shared_resources=new_account.use_shared_resources,
        )
        account = Account.objects.get(account_number=account_number)
        if not acting_user.is_superuser:
            join_as_administrator(acting_user, account)
    logger.info("user %s created account %s", acting_user.pk, account.pk)
    return account_number


def new_account_result(new_account: NewAccount, acting_user: User, dry_run: bool) -> NewAccountResult:
    """
    Check or create one account of a request.

    :param new_account: The new account.
    :param acting_user: The user who creates it.
    :param dry_run: Whether to only check it.
    :returns: The result: ``refused``, with why, if it can't be created.
    """
    new_account = new_account.stripped()
    given_number = new_account.account_number
    try:
        if dry_run:
            check_new_account(new_account, acting_user)
            return NewAccountResult(status="new", message="", account_number=given_number)
        account_number = create_new_account(new_account, acting_user)
        return NewAccountResult(status="created", message="", account_number=account_number)
    except NewAccountRefusedError as e:
        return NewAccountResult(status="refused", message=str(e), account_number=given_number)
    except CommandError:
        logger.warning("user %s could not create an account: the command refused it", acting_user.pk)
    # pylint: disable=broad-except
    except Exception as e:
        # one account's unexpected failure doesn't hide what happened to the others.
        logger.error("user %s could not create an account: %s", acting_user.pk, type(e).__name__)
    return NewAccountResult(
        status="refused", message=_("The account could not be created."), account_number=given_number
    )


def keep_selected_profile(request: http.HttpRequest, user: User) -> None:
    """
    Keep the session on the profile that the console acts as, before its user gets a newer one.

    :param request: The request, whose session may have a chosen profile already.
    :param user: The request's user.
    """
    if request.session.get(SELECTED_USER_PROFILE_SESSION_KEY):
        return
    user_profile = UserProfile.objects.filter(user=user).order_by("-pk").first()
    if user_profile is not None:
        request.session[SELECTED_USER_PROFILE_SESSION_KEY] = user_profile.pk


def everyone(user: User) -> Optional[NewUserAccount]:
    """
    Return the Smarter account, for a user who may share an account with the whole platform.

    :param user: The user.
    :returns: The account, or None for a user who isn't a superuser.
    """
    if not user.is_superuser:
        return None
    root = Account.objects.filter(account_number=SMARTER_ACCOUNT_NUMBER).first()
    if root is None:
        return None
    return account_choice(root)


def new_accounts_options(user: User) -> NewAccountsOptions:
    """
    Return the choices that a user has on the Add New Account page.

    :param user: The user.
    :returns: The choices. The time zone starts as the one that Smarter's servers run in, the
        language as the web console's default, and the country and currency as the Account manifest's, which the page
        replaces with those of the user's browser.
    """
    manifest_fields = SAMAccountSpecConfig.model_fields
    defaults = NewAccountDefaults(
        country=manifest_fields["country"].default,
        language=settings.LANGUAGE_CODE,
        timezone=timezone.get_default_timezone_name(),
        currency=manifest_fields["currency"].default,
    )
    # e.g. America/Denver and UTC, but not the old aliases without a region, e.g. EST5EDT, nor Etc/GMT+7.
    timezones = []
    for name in sorted(zoneinfo.available_timezones()):
        if name == "UTC" or ("/" in name and not name.startswith("Etc/")):
            timezones.append(name)
    return NewAccountsOptions(
        everyone=everyone(user),
        defaults=defaults,
        countries=sorted(country.alpha_2 for country in pycountry.countries),
        timezones=timezones,
        currencies=sorted(currency.alpha_3 for currency in pycountry.currencies),
    )


class NewAccountsView(SmarterAuthenticatedNeverCachedWebView):
    """
    The choices on the Add New Account page (``GET``), and checking or creating accounts (``POST``).

    Both answer 403 to a user who is neither staff nor a superuser.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the choices that the user has.

        :param request: The request.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewAccountsOptions`, as JSON.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can add accounts."), status=HTTPStatus.FORBIDDEN)
        options = new_accounts_options(user)
        return http.JsonResponse(options.to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Check or create the accounts in the body, a :class:`~smarter.apps.core.account.api.web.contract.NewAccountsRequest`.

        :param request: The request.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewAccountsResponse`, as JSON, with a result for
            each account, in the same order, or 400 for an invalid body.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can add accounts."), status=HTTPStatus.FORBIDDEN)
        try:
            body = NewAccountsRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", user.pk, type(e).__name__)
            return errors_response(_("Invalid request."))
        if not body.dry_run and not user.is_superuser:
            keep_selected_profile(request, user)
        results = []
        for new_account in body.accounts:
            result = new_account_result(new_account, user, body.dry_run)
            results.append(result)
        response = NewAccountsResponse(results=results)
        return http.JsonResponse(response.to_json(), status=HTTPStatus.OK)


__all__ = ["NewAccountRefusedError", "NewAccountsView"]
