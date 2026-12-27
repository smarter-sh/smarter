"""
The Add New Account page's api: check accounts before they are created, and create them.

An administrator often creates several accounts at once, such as one for each section of a course or each department of
a company. The page therefore accepts many rows, from a CSV file or a spreadsheet, and this api can check them all
before it creates any.

**What it provides**

- ``GET /api/web/account/new-accounts/``: the page's choices: the countries, time zones and currencies. The page finds
  the accounts under which a new one can be created with
  :mod:`smarter.apps.core.account.api.web.administered_accounts`.
- ``POST`` to the same path: check, or create, up to :data:`~smarter.apps.core.account.const.MAX_NEW_ACCOUNTS`
  accounts. With ``dryRun``, nothing is saved, and each result says whether the account can be created.
- :func:`find_parent` and :func:`check_share_scope`: the rules of the account hierarchy, which the Account page
  (:mod:`smarter.apps.core.account.api.web.account_editor`) and the sharing diagram
  (:mod:`smarter.apps.core.account.api.web.sharing_map`) apply too.

**How it works**

For example, a staff user creates accounts for the four sections of a course. The page first posts them with
``dryRun``, and shows any that would be refused. It then posts them without it. :func:`create_new_account` creates
each one with ``manage.py create_account``, in a transaction of its own, so an account that is refused doesn't prevent
the others from being created. The response has a result for each account, in the same order.

An existing account is never changed: an account whose company name or number is taken is refused.

**Rules**

Only a staff user or a superuser may call the endpoint, as for the Add New User page
(:mod:`smarter.apps.core.account.api.web.new_users`). An account's ``parent`` and ``shareScope`` decide who can read
whose resources, so they follow :doc:`ADR-036 </adr/036-account-hierarchy>`:

- A user creates an account only under one that they administer. Only a superuser creates one without a parent,
  because the owner of a top-level account is billed for its usage.
- An account shares its resources only with the accounts under itself or under one of its ancestors. Only a superuser
  shares them with the Smarter account, which means every account on the platform.

A staff user becomes a member of each account that they create, as its administrator, because staff may add users only
to accounts to which they belong. They aren't sent the account's welcome email. A superuser administers every account,
and doesn't join. The console acts as a user's newest profile until they choose one, so the request also keeps the
staff user's session on the profile that it was using: see :func:`keep_selected_profile`.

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

from smarter.apps.core.account.hierarchy.sharing import ancestor_ids
from smarter.apps.core.account.membership.new_accounts import (
    ACCOUNT_DETAIL_FIELDS,
    SHARE_WITH_SELF,
    AccountConflictError,
    AccountDetailError,
    AccountDetails,
    check_account_details,
    check_account_is_new,
    run_create_account,
)
from smarter.apps.core.account.models import (
    Account,
    AccountContact,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.session.profile_selection import (
    SELECTED_USER_PROFILE_SESSION_KEY,
)
from smarter.apps.core.account.validators import (
    ACCOUNT_DEFAULT_COUNTRY,
    ACCOUNT_DEFAULT_CURRENCY,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json, logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .administered_accounts import (
    account_choice,
    accounts_to_add_to,
    may_add_users,
)
from .contract import (
    NewAccount,
    NewAccountDefaults,
    NewAccountResult,
    NewAccountsOptions,
    NewAccountsRequest,
    NewAccountsResponse,
    NewUserAccount,
)
from .views import errors_response

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

MAX_COMPANY_NAME_LENGTH = 255
"""The longest company name that an account may have, in characters."""

PLACEHOLDER_ACCOUNT_NUMBER = "9999-9999-9999"
"""
The account number that stands for none.

An account that is saved with it gets a random one, so a user may not enter it.
"""


class NewAccountRefusedError(Exception):
    """
    An account that can't be created or changed.

    Its message is the reason, in the user's language.

    The functions that validate an account raise it, for example when the company name is taken, or the user doesn't
    administer the parent. On the Add New Account page, the message becomes that of the account's ``refused`` result,
    and the request goes on with the next account. The Account page and the sharing diagram answer ``400`` with the
    message.
    """


def detail_error_message(error: AccountDetailError) -> str:
    """
    Return the message for the user about a detail of an account that was refused.

    :param error: The error, which has the detail's name and why it was refused.
    :returns: The message, in the user's language.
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
    Return a new account's details in the form that the ``create_account`` command accepts.

    :param new_account: The new account.
    :returns: The details. An empty one is None, so that the model's default applies.
    """
    values = {}
    for name in ACCOUNT_DETAIL_FIELDS:
        values[name] = getattr(new_account, name) or None
    return AccountDetails(**values)


def find_parent(new_account: NewAccount, acting_user: User) -> Optional[Account]:
    """
    Return the account under which another one is to be placed.

    :param new_account: The account, new or changed.
    :param acting_user: The user who creates or changes it, who must administer the parent.
    :returns: The parent, or None for directly under the Smarter account.
    :raises NewAccountRefusedError: If the parent doesn't exist or the user doesn't administer it, which have the same
        message, or if there is no parent and the user isn't a superuser.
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
    Check that an account may share its resources as its ``share_scope`` says.

    :param new_account: The account, new or changed.
    :param parent: The account's parent, or None for directly under the Smarter account.
    :param acting_user: The user who creates or changes it.
    :raises NewAccountRefusedError: If the share scope is neither the account itself nor an ancestor, or if it is the
        Smarter account and the user isn't a superuser.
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

    Nothing is saved.

    :param new_account: The new account.
    :param acting_user: The user who creates it.
    :raises NewAccountRefusedError: If a value is invalid, or another account has its company name or number.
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
    Add a staff user to the account that they created, as its administrator, without sending them the welcome email.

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
    Create an account with ``manage.py create_account``, and add the staff user who created it.

    :param new_account: The new account. Without an account number, it gets a random one.
    :param acting_user: The user who creates it. A superuser isn't added.
    :returns: The account's number.
    :raises NewAccountRefusedError: If the account can't be created.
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
    Check or create one of a request's accounts, and return the result.

    An unexpected failure is logged and reported as ``refused``, so that the response still has the results of the
    other accounts.

    :param new_account: The new account.
    :param acting_user: The user who creates it.
    :param dry_run: Whether to only check it.
    :returns: ``new`` for an account that can be created, ``created``, or ``refused`` with the reason.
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
    Store the profile that the web console acts as in the session, before its user gets a newer one.

    Without a stored profile, the console acts as the user's newest, so it would switch to the account that they just
    created.

    :param request: The request, whose session may already have a selected profile, which is then kept.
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
    :returns: The account's number and name, or None for a user who isn't a superuser.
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
    :returns: The choices, and the values with which the page starts. The time zone is that of Smarter's servers, the
        language is the web console's default, and the country and currency are those of the Account manifest. The
        page replaces the country and currency with those of the user's browser.
    """
    defaults = NewAccountDefaults(
        country=ACCOUNT_DEFAULT_COUNTRY,
        language=settings.LANGUAGE_CODE,
        timezone=timezone.get_default_timezone_name(),
        currency=ACCOUNT_DEFAULT_CURRENCY,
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
    Return the choices on the Add New Account page (``GET``), and check or create accounts (``POST``).

    Route: ``/api/web/account/new-accounts/``. Both need a staff user or a superuser, and answer ``403`` to anyone
    else.

    ``POST`` answers ``200`` even if accounts are refused: each account has a result of its own, in the order of the
    request, so the page can show what is wrong with each. ``400`` means that the body itself is invalid, and that
    nothing was created.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the choices that the user has on the page.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewAccountsOptions`, as JSON; or ``403``.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can add accounts."), status=HTTPStatus.FORBIDDEN)
        options = new_accounts_options(user)
        return http.JsonResponse(options.to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Check or create the accounts in the body.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.NewAccountsRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewAccountsResponse`, as JSON, with a result
            for each account, in the same order; ``400`` for an invalid body; or ``403``.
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
