"""
What a user's permission settings result in, under the console's account api, ``/api/web/account/user-permission-map/``.

The Users page draws it under the Permissions section, and asks again as the signed-in user changes the form: ``GET``
takes the ``user``'s id, the ``account`` whose settings the form has, and the form's ``role``, ``isActive``,
``isAccountAdmin`` and ``isTest``, which needn't be saved. It answers with every account that the user belongs to, whether
they manage every resource in each, and what they may and may not do on the platform. Nothing is saved.

Each answer comes from the rules that the platform applies, on a copy of the user that is never saved:
:func:`~smarter.apps.core.account.models.user_administers_account` for who manages an account's resources,
:func:`~smarter.apps.core.account.utils.hierarchy.readable_account_ids` for whose resources they can use, and
:func:`~smarter.apps.core.account.api.web.administered_accounts.accounts_to_add_to` and
:func:`~smarter.apps.core.account.api.web.administered_accounts.accounts_below` for which users and accounts staff change.
So the diagram and the platform never disagree.

The settings are checked as they are when they are saved (:mod:`smarter.apps.core.account.api.web.user_editor`), so nobody
learns what a change would do that they couldn't make. An account that the signed-in user may not open isn't named: the
answer only says that there are some.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Iterable, Literal, Optional

from django import http
from django.utils.translation import gettext as _

from smarter.apps.core.account.api.web.administered_accounts import (
    account_choice,
    accounts_below,
    accounts_to_add_to,
    accounts_to_open,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    ExistingUser,
    PermissionAccount,
    PermissionScope,
    UserPermission,
    UserPermissionMap,
)
from smarter.apps.core.account.api.web.user_editor import (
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
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
    user_administers_account,
)
from smarter.apps.core.account.utils.hierarchy import (
    readable_account_ids,
    root_account_id,
)
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView

MAX_PERMISSION_ACCOUNTS = 5
"""The most accounts that each permission of the diagram names."""

ROLES = ("user", "staff", "superuser")
"""The roles that the form may send."""

Administers = Literal["superuser", "staff", "account_admin", "no"]


def form_values(params: http.QueryDict, saved: ExistingUser) -> ExistingUser:
    """
    Return a user's values, with the permission settings that are in the form.

    :param params: The request's parameters. One that is missing is as it is saved.
    :param saved: The user's values, as the page shows them.
    :returns: The values.
    :raises UserRefusedError: If the role isn't one.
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
    Give a user, and their profile in the form's account, the form's settings, without saving them.

    :param user: The user, whom the acting user may find. Changed in memory only.
    :param user_profile: Their profile in the form's account, if any. Changed in memory only.
    :param params: The request's parameters.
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
    Return whether a user manages every resource of one of their accounts, and why.

    :param user: The user, with the form's settings.
    :param user_profile: Their profile in the account, with the form's settings if it is the form's account.
    :returns: Their role that does it, ``account_admin``, or ``no``.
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
    Works out what a user may do, from their settings as the form has them.

    :param user: The user, with the form's settings, never saved.
    :param profiles: Every profile of the user, the form's with its settings.
    :param acting_user: The signed-in user, who learns the names of the accounts that they may open, and the Smarter
        account's.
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
        Return some accounts as the diagram names them.

        :param account_ids: Their ids.
        :returns: The first of them, the Smarter account first and then by name, how many more there are, and whether
            there are some that the signed-in user may not know of.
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
        Return every account on the platform, which the diagram doesn't name.

        :returns: The scope.
        """
        return PermissionScope(is_everywhere=True, accounts=[], more=0, has_hidden=False)

    def nowhere(self) -> PermissionScope:
        """
        Return no account: of a permission that is no account's, or that the user hasn't.

        :returns: The scope.
        """
        return PermissionScope(is_everywhere=False, accounts=[], more=0, has_hidden=False)

    def shared_ids(self) -> list[int]:
        """
        Return the accounts whose resources the user may use, besides those of their own accounts.

        :returns: Their ids.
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

        :returns: The permission.
        """
        return UserPermission(kind="own_resources", state="granted", reason="member", scope=self.scope(self.member_ids))

    def shared_resources(self) -> UserPermission:
        """
        Return the permission to use the resources that other accounts share with the user's.

        :returns: The permission.
        """
        if self.user.is_superuser:
            return UserPermission(kind="shared_resources", state="granted", reason="superuser", scope=self.everywhere())
        shared_ids = self.shared_ids()
        if not shared_ids:
            return UserPermission(kind="shared_resources", state="denied", reason="none", scope=self.nowhere())
        return UserPermission(kind="shared_resources", state="granted", reason="member", scope=self.scope(shared_ids))

    def manage_resources(self) -> UserPermission:
        """
        Return the permission to manage every resource of an account, not only the user's own.

        :returns: The permission.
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
        Return a permission that staff and superusers have.

        :param kind: The permission.
        :param scope: Its accounts, if staff have it.
        :returns: The permission.
        """
        if self.user.is_superuser:
            return UserPermission(kind=kind, state="granted", reason="superuser", scope=scope)
        if self.user.is_staff:
            return UserPermission(kind=kind, state="granted", reason="staff", scope=scope)
        return UserPermission(kind=kind, state="denied", reason="needs_staff", scope=self.nowhere())

    def manage_users(self) -> UserPermission:
        """
        Return the permission to add users to the user's accounts, and to change them.

        :returns: The permission.
        """
        scope = self.everywhere()
        if not self.user.is_superuser:
            account_ids = accounts_to_add_to(self.user).values_list("pk", flat=True)
            scope = self.scope(account_ids)
        return self.by_role("manage_users", scope)

    def manage_accounts(self) -> UserPermission:
        """
        Return the permission to change the settings of the accounts under the user's.

        :returns: The permission.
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

        :returns: The permission.
        """
        if self.user.is_superuser:
            return UserPermission(kind="everything", state="granted", reason="superuser", scope=self.everywhere())
        return UserPermission(kind="everything", state="denied", reason="needs_superuser", scope=self.nowhere())

    def permissions(self) -> list[UserPermission]:
        """
        Return what the user may and may not do, one of each kind, from the least to the most.

        :returns: The permissions. Those that the user has are blocked if they may not sign in.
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
    Return the accounts of a user that the signed-in user administers, as the diagram shows them.

    :param user: The user, with the form's settings.
    :param profiles: Their profiles in those accounts, by the account's name.
    :param shown: Their profile in the form's account, if any.
    :returns: The accounts.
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
    Return what a user's permission settings result in.

    :param user: The user, whom the acting user may find.
    :param acting_user: The signed-in user.
    :param params: The request's parameters: the form's ``account`` and settings.
    :returns: The diagram's answer.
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
    What a user's permission settings result in, before they are saved.

    It answers 403 to a user who is neither staff nor a superuser, 404 for a user whom they may not find, and 400, with
    why, for settings that they couldn't save.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return what a user may and may not do, in each of their accounts.

        :param request: The request, whose ``user`` is the user's id, ``account`` the number of the account whose
            settings the form has, and ``role``, ``isActive``, ``isAccountAdmin`` and ``isTest`` the form's.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.UserPermissionMap`, as JSON.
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
