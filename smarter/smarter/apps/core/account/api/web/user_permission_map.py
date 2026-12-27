"""
The Permissions diagram of the Users page: what a user may do with the permission settings in the form, saved or not.

A user's role, whether they are active, and whether they are an account administrator have effects that are hard to
predict, especially for a user in several accounts. The Users page therefore draws a diagram of them, and requests it
again whenever the signed-in user changes the form. Nothing is saved.

**How it works**

For example, an administrator opens user 42, selects the staff role, and hasn't saved it. The page sends
``GET /api/web/account/user-permission-map/?user=42&account=1234-5678-9012&role=staff``. The parameters are:

- ``user``: the user's id.
- ``account``: the number of the account whose settings are in the form.
- ``role``, ``isActive``, ``isAccountAdmin`` and ``isTest``: the form's settings. One that is missing has its saved
  value.

:func:`user_permission_map` applies the settings to a copy of the user in memory, which is never saved, and
:class:`UserPermissionMapBuilder` derives the permissions from it. The response has each account that the user belongs
to, whether they manage all of its resources, and what they may and may not do on the platform.

The builder calls the same functions that enforce the permissions elsewhere, so the diagram can't differ from what the
platform does:

- :func:`~smarter.apps.core.account.models.user_administers_account`: who manages all of an account's resources.
- :func:`~smarter.apps.core.account.hierarchy.sharing.readable_account_ids`: whose resources an account can use.
- :func:`~smarter.apps.core.account.api.web.administered_accounts.accounts_to_add_to` and
  :func:`~smarter.apps.core.account.api.web.administered_accounts.accounts_below`: the users and accounts that staff
  may change.

**Rules**

- The settings are validated as they are when they are saved (:mod:`smarter.apps.core.account.api.web.user_editor`). A
  user who couldn't save a change can't see its effect either.
- An account that the signed-in user may not open isn't named. The response says only that there are more.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Iterable, Literal, Optional

from django import http
from django.utils.translation import gettext as _

from smarter.apps.core.account.hierarchy.sharing import (
    readable_account_ids,
    root_account_id,
)
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
    user_administers_account,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView

from .administered_accounts import (
    account_choice,
    accounts_below,
    accounts_to_add_to,
    accounts_to_open,
    may_add_users,
)
from .contract import (
    ExistingUser,
    PermissionAccount,
    PermissionScope,
    UserPermission,
    UserPermissionMap,
)
from .user_editor import (
    UserRefusedError,
    change_role,
    check_superuser_remains,
    choose_profile,
    existing_values,
    locked_fields,
    user_not_found_response,
    users_to_find,
    visible_profiles,
)
from .views import errors_response

MAX_PERMISSION_ACCOUNTS = 5
"""The largest number of accounts that a permission of the diagram names.

The others are only counted.
"""

ROLES = ("user", "staff", "superuser")
"""The values that the ``role`` query parameter may have."""

Administers = Literal["superuser", "staff", "account_admin", "no"]


def form_values(params: http.QueryDict, saved: ExistingUser) -> ExistingUser:
    """
    Return a user's values, with those of the request's permission settings.

    :param params: The query parameters. A setting that is missing keeps its saved value.
    :param saved: The user's saved values.
    :returns: The values.
    :raises UserRefusedError: If ``role`` isn't one of :data:`ROLES`.
    """
    changes: dict[str, str | bool] = {}
    role = params.get("role", saved.role)
    if role not in ROLES:
        raise UserRefusedError(_("Invalid request."))
    changes["role"] = role
    for param, name in (("isActive", "is_active"), ("isAccountAdmin", "is_account_admin"), ("isTest", "is_test")):
        if param in params:
            changes[name] = params[param] != "false"
    return saved.model_copy(update=changes)


def apply_form(user: User, user_profile: Optional[UserProfile], params: http.QueryDict, acting_user: User) -> None:
    """
    Apply the form's settings to a user and their profile, in memory only.

    :param user: The user, whom the acting user may find. The object is changed but not saved.
    :param user_profile: Their profile in the form's account, or None if there is none. The object is changed but not
        saved.
    :param params: The query parameters.
    :param acting_user: The signed-in user.
    :raises UserRefusedError: If the acting user couldn't save these settings.
    """
    saved = existing_values(user, user_profile)
    values = form_values(params, saved)
    changed = set()
    for name in ExistingUser.model_fields:
        if getattr(values, name) != getattr(saved, name):
            changed.add(name)
    if changed & locked_fields(user, user_profile, acting_user):
        raise UserRefusedError(_("You can't change some of these values."))
    was_active_superuser = user.is_superuser and user.is_active
    if "role" in changed:
        change_role(user, values.role, acting_user)
    user.is_active = values.is_active
    if was_active_superuser:
        check_superuser_remains(user)
    if user_profile is not None:
        user_profile.is_account_admin = values.is_account_admin
        user_profile.is_test = values.is_test


def administers(user: User, user_profile: UserProfile) -> Administers:
    """
    Return whether a user manages every resource of one of their accounts, and which of their settings allows it.

    :param user: The user, with the form's settings.
    :param user_profile: Their profile in the account, with the form's settings if it is the form's account.
    :returns: ``superuser``, ``staff`` or ``account_admin``, or ``no`` if they manage only their own resources.
    """
    if not user_administers_account(user, user_profile):
        return "no"
    if user.is_superuser:
        return "superuser"
    if user.is_staff:
        return "staff"
    return "account_admin"


class UserPermissionMapBuilder:
    """
    Derive what a user may do from their permission settings, as the Users page's diagram shows it.

    :func:`user_permission_map` creates one for each request, with a user to whom it has applied the form's settings.
    :meth:`permissions` returns the result: one :class:`~smarter.apps.core.account.api.web.contract.UserPermission` of
    each kind, granted or denied, with the reason and the accounts to which it applies. The other methods each work
    out one of those permissions, or the accounts of one.

    The names of accounts are for the signed-in user, not for the user whom the diagram is about. An account that the
    signed-in user may not open is left out, and only
    :attr:`~smarter.apps.core.account.api.web.contract.PermissionScope.has_hidden` says that there is one. The Smarter
    account is always named.

    :param user: The user, with the form's settings. It is never saved.
    :param profiles: Every profile of the user. The one in the form's account has the form's settings.
    :param acting_user: The signed-in user.
    """

    def __init__(self, user: User, profiles: list[UserProfile], acting_user: User):
        self.user = user
        self.profiles = profiles
        self.member_ids = [profile.account_id for profile in profiles]  # type: ignore[attr-defined]
        self.visible = set(accounts_to_open(acting_user).values_list("pk", flat=True))
        root_id = root_account_id()
        if root_id is not None:
            self.visible.add(root_id)
        self.root_id = root_id

    def scope(self, account_ids: Iterable[int]) -> PermissionScope:
        """
        Return a permission's accounts, without the names that the signed-in user may not know.

        :param account_ids: The ids of the accounts to which the permission applies.
        :returns: The first :data:`MAX_PERMISSION_ACCOUNTS` of them, the Smarter account first and then by name; the
            number of the others; and whether there are some that the signed-in user may not open.
        """
        all_ids = set(account_ids)
        visible_ids = all_ids.intersection(self.visible)
        accounts = list(Account.objects.filter(pk__in=visible_ids))
        accounts.sort(key=lambda account: (account.pk != self.root_id, (account.company_name or "").lower()))
        named = []
        for account in accounts[:MAX_PERMISSION_ACCOUNTS]:
            named.append(account_choice(account))
        return PermissionScope(
            is_everywhere=False,
            accounts=named,
            more=len(accounts) - len(named),
            has_hidden=len(visible_ids) < len(all_ids),
        )

    def everywhere(self) -> PermissionScope:
        """
        Return the scope of a permission that applies to every account on the platform.

        It names none of them.

        :returns: The scope.
        """
        return PermissionScope(is_everywhere=True, accounts=[], more=0, has_hidden=False)

    def nowhere(self) -> PermissionScope:
        """
        Return the scope of a permission that is denied, or doesn't apply to accounts, such as the Django admin site.

        :returns: The scope, without accounts.
        """
        return PermissionScope(is_everywhere=False, accounts=[], more=0, has_hidden=False)

    def shared_ids(self) -> list[int]:
        """
        Return the accounts that share their resources with the user's accounts.

        :returns: The accounts' ids, without those of the user's own accounts.
        """
        retval: list[int] = []
        for account_id in self.member_ids:
            for readable_id in readable_account_ids(account_id):
                if readable_id in self.member_ids:
                    continue
                if readable_id in retval:
                    continue
                retval.append(readable_id)
        return retval

    def own_resources(self) -> UserPermission:
        """
        Return the permission to use the user's own resources, in each of their accounts.

        Every user has it.

        :returns: The permission.
        """
        return UserPermission(kind="own_resources", state="granted", reason="member", scope=self.scope(self.member_ids))

    def shared_resources(self) -> UserPermission:
        """
        Return the permission to use the resources that other accounts share with the user's accounts.

        :returns: The permission. It is denied if no account shares any with them.
        """
        if self.user.is_superuser:
            return UserPermission(kind="shared_resources", state="granted", reason="superuser", scope=self.everywhere())
        shared_ids = self.shared_ids()
        if not shared_ids:
            return UserPermission(kind="shared_resources", state="denied", reason="none", scope=self.nowhere())
        return UserPermission(kind="shared_resources", state="granted", reason="member", scope=self.scope(shared_ids))

    def manage_resources(self) -> UserPermission:
        """
        Return the permission to manage every resource of an account, instead of only the user's own.

        :returns: The permission, with the accounts in which the user has it.
        """
        if self.user.is_superuser:
            return UserPermission(kind="manage_resources", state="granted", reason="superuser", scope=self.everywhere())
        administered_ids = []
        for profile in self.profiles:
            if administers(self.user, profile) != "no":
                administered_ids.append(profile.account_id)  # type: ignore[attr-defined]
        if not administered_ids:
            return UserPermission(kind="manage_resources", state="denied", reason="needs_admin", scope=self.nowhere())
        reason: Literal["staff", "account_admin"] = "account_admin"
        if self.user.is_staff:
            reason = "staff"
        return UserPermission(
            kind="manage_resources", state="granted", reason=reason, scope=self.scope(administered_ids)
        )

    def by_role(self, kind: Literal["manage_users", "django_admin"], scope: PermissionScope) -> UserPermission:
        """
        Return a permission that every staff user and superuser has, and no other user.

        :param kind: The kind of permission.
        :param scope: The accounts to which it applies, if the user has it.
        :returns: The permission.
        """
        if self.user.is_superuser:
            return UserPermission(kind=kind, state="granted", reason="superuser", scope=scope)
        if self.user.is_staff:
            return UserPermission(kind=kind, state="granted", reason="staff", scope=scope)
        return UserPermission(kind=kind, state="denied", reason="needs_staff", scope=self.nowhere())

    def manage_users(self) -> UserPermission:
        """
        Return the permission to add users to accounts, and to change them.

        :returns: The permission. For a staff user, it applies to the accounts to which they belong.
        """
        scope = self.everywhere()
        if not self.user.is_superuser:
            account_ids = accounts_to_add_to(self.user).values_list("pk", flat=True)
            scope = self.scope(account_ids)
        return self.by_role("manage_users", scope)

    def manage_accounts(self) -> UserPermission:
        """
        Return the permission to change the settings of accounts.

        :returns: The permission. For a staff user, it applies to the accounts under those to which they belong, and
            is denied if there are none.
        """
        if self.user.is_superuser:
            return UserPermission(kind="manage_accounts", state="granted", reason="superuser", scope=self.everywhere())
        if not self.user.is_staff:
            return UserPermission(kind="manage_accounts", state="denied", reason="needs_staff", scope=self.nowhere())
        below_ids = accounts_below(self.user)
        if not below_ids:
            return UserPermission(kind="manage_accounts", state="denied", reason="none", scope=self.nowhere())
        return UserPermission(kind="manage_accounts", state="granted", reason="staff", scope=self.scope(below_ids))

    def everything(self) -> UserPermission:
        """
        Return the permission to read and change everything, in every account.

        Only a superuser has it.

        :returns: The permission.
        """
        if self.user.is_superuser:
            return UserPermission(kind="everything", state="granted", reason="superuser", scope=self.everywhere())
        return UserPermission(kind="everything", state="denied", reason="needs_superuser", scope=self.nowhere())

    def permissions(self) -> list[UserPermission]:
        """
        Return what the user may and may not do.

        :returns: One permission of each kind, from the least to the most powerful. For an inactive user, who can't
            sign in, the granted ones are ``blocked``.
        """
        retval = [
            self.own_resources(),
            self.shared_resources(),
            self.manage_resources(),
            self.manage_users(),
            self.manage_accounts(),
            self.by_role("django_admin", self.nowhere()),
            self.everything(),
        ]
        if self.user.is_active:
            return retval
        blocked = []
        for permission in retval:
            if permission.state == "granted":
                permission = permission.model_copy(update={"state": "blocked", "reason": "inactive"})
            blocked.append(permission)
        return blocked


def permission_accounts(
    user: User, profiles: list[UserProfile], shown: Optional[UserProfile]
) -> list[PermissionAccount]:
    """
    Return a user's accounts as the diagram shows them.

    :param user: The user, with the form's settings.
    :param profiles: The user's profiles in the accounts that the signed-in user administers, by the account's name.
    :param shown: The user's profile in the form's account, or None if there is none.
    :returns: The accounts, in the same order.
    """
    retval = []
    for profile in profiles:
        choice = account_choice(profile.account)
        is_shown = shown is not None and profile.pk == shown.pk
        account = PermissionAccount(
            account_number=choice.account_number,
            name=choice.name,
            is_shown=is_shown,
            is_active=profile.account.is_active,
            administers=administers(user, profile),
            is_test=profile.is_test,
        )
        retval.append(account)
    return retval


def user_permission_map(user: User, acting_user: User, params: http.QueryDict) -> UserPermissionMap:
    """
    Return the effect of a user's permission settings.

    :param user: The user, whom the acting user may find.
    :param acting_user: The signed-in user.
    :param params: The query parameters: the form's ``account`` and settings.
    :returns: The user's accounts, and what the user may do. Every account counts. Of those that the signed-in user
        doesn't administer, only the number of them is returned.
    :raises UserRefusedError: If the acting user couldn't save these settings.
    """
    visible = visible_profiles(user, acting_user)
    shown = choose_profile(visible, user, params.get("account", "").strip())
    apply_form(user, shown, params, acting_user)
    # the user's other accounts count too, with their profiles there as they are saved.
    visible_ids = [profile.pk for profile in visible]
    others = UserProfile.objects.filter(user=user).exclude(pk__in=visible_ids).select_related("account")
    profiles = [*visible, *others]
    builder = UserPermissionMapBuilder(user, profiles, acting_user)
    return UserPermissionMap(
        accounts=permission_accounts(user, visible, shown),
        hidden_accounts=len(profiles) - len(visible),
        permissions=builder.permissions(),
    )


class UserPermissionMapView(SmarterAuthenticatedNeverCachedWebView):
    """
    Show the effect of a user's permission settings on the Users page, before they are saved.

    Route: ``GET /api/web/account/user-permission-map/``. The page calls it when it opens a user, and again whenever
    the form's settings change, which are the query parameters: see the module's docstring. Nothing is saved.

    It needs a staff user or a superuser, and answers ``403`` to anyone else. A user whom the signed-in user may not
    find is ``404``. Settings that the signed-in user couldn't save are ``400``, with the reason.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return what a user may and may not do with the form's settings.

        :param request: The request, whose query parameters are ``user``, ``account``, ``role``, ``isActive``,
            ``isAccountAdmin`` and ``isTest``.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.UserPermissionMap`, as JSON; or ``400``,
            ``403`` or ``404``.
        """
        acting_user = get_resolved_user(request.user)
        if not isinstance(acting_user, User) or not may_add_users(acting_user):
            return errors_response(_("Only staff can change users."), status=HTTPStatus.FORBIDDEN)
        user_id = request.GET.get("user", "")
        if not user_id.isdecimal():
            return user_not_found_response()
        user = users_to_find(acting_user).filter(pk=int(user_id)).first()
        if user is None:
            return user_not_found_response()
        try:
            response = user_permission_map(user, acting_user, request.GET)
        except UserRefusedError as e:
            return errors_response(str(e))
        return http.JsonResponse(response.to_json(), status=HTTPStatus.OK)


__all__ = ["MAX_PERMISSION_ACCOUNTS", "UserPermissionMapView"]
