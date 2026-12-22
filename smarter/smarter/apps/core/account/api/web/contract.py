"""
The contract of the console's account api, ``/api/web/account/``: its request bodies and responses, as Pydantic models.

Signing in, signing out and activating an account answer with the new
:class:`~smarter.apps.backoffice.api.web.session.contract.ConsoleSession`, so that the console needn't ask again.
Signing up, asking for a new activation link and the password reset endpoints answer with an
:class:`AccountMessage`. A refused request answers with an
:class:`AccountErrors`: a message for the whole form, and one or more messages per field, which the
console shows beside the fields. The JSON is camelCase.

The Add New User page's requests and responses, :class:`NewUsersRequest` and the models around it, are here too: see
:mod:`smarter.apps.core.account.api.web.new_users`. So are the Add New Account page's, :class:`NewAccountsRequest` and
:class:`NewAccountsResponse`: see :mod:`smarter.apps.core.account.api.web.new_accounts`. Both pages suggest accounts with
:class:`AdministeredAccounts`: see :mod:`smarter.apps.core.account.api.web.administered_accounts`. The Add New Account page
suggests a country's :class:`Regions`: see :mod:`smarter.apps.core.account.api.web.regions`.

The Account page changes an account, an :class:`AccountDetail`: see :mod:`smarter.apps.core.account.api.web.account_editor`.
The page draws what the account's sharing results in, a :class:`SharingMap`: see
:mod:`smarter.apps.core.account.api.web.sharing_map`.
The Users page finds users with :class:`FoundUsers`, and changes one, a :class:`UserDetail`: see
:mod:`smarter.apps.core.account.api.web.user_editor`. It draws what the user's permissions result in, a
:class:`UserPermissionMap`: see :mod:`smarter.apps.core.account.api.web.user_permission_map`.

The models are part of the console's schema, ``console-session.schema.json``: see
:func:`smarter.apps.backoffice.api.web.session.contract.contract_schema`.
"""

from typing import Literal, Optional

from pydantic import Field

from smarter.apps.core.account.const import MAX_NEW_ACCOUNTS, MAX_NEW_USERS
from smarter.apps.core.platform.console.contract import ConsoleSessionModel


class SignInRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/login/``."""

    email: str = Field(..., description="The email address.")
    password: str = Field(..., description="The password.")


class SignUpRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/register/``."""

    email: str = Field(..., description="The email address, which is also the username.")
    password: str = Field(..., description="The password, which Django's password validators must accept.")


class PasswordResetRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/password-reset-request/``."""

    email: str = Field(..., description="The email address to send the link to.")


class ActivationResendRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/activation-resend/``."""

    email: str = Field(..., description="The email address to send a new activation link to.")


class NewPasswordRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/password-reset/<uidb64>/<token>/``."""

    password: str = Field(..., description="The new password, which Django's password validators must accept.")
    password_confirm: str = Field(..., description="The new password again.")


class AccountMessage(ConsoleSessionModel):
    """A request that succeeded, with a message for the user."""

    detail: str = Field(..., description="What happened, in the session's language.")


class AccountErrors(ConsoleSessionModel):
    """A request that was refused, with why."""

    detail: str = Field(..., description="Why, for the whole form, in the session's language.")
    field_errors: dict[str, list[str]] = Field(
        ...,
        description="The messages of each field that was refused, by its camelCase name; empty when none was.",
    )


class NewUser(ConsoleSessionModel):
    """A user to add to an account, as a row of the Add New User page has them."""

    username: str = Field(..., description="The username.")
    email: str = Field(..., description="The email address.")
    first_name: str = Field(..., description="The first name.")
    last_name: str = Field(..., description="The last name.")
    password: str = Field(
        ..., repr=False, description="The password, or empty: the user then chooses one with Forgot Password."
    )
    role: Literal["user", "staff", "superuser"] = Field(
        ..., description="What the user may do. Only a superuser may add a superuser."
    )
    is_account_admin: bool = Field(
        ...,
        description="Whether the user administers this account, and only this one. Staff and superusers always do.",
    )
    is_test: bool = Field(
        ...,
        description="Whether the user is for tests: they get no emails, and the platform's unit tests delete them.",
    )
    send_password_email: bool = Field(
        ..., description="Whether to email the user their password, entered or random, if they are new."
    )

    def stripped(self) -> "NewUser":
        """
        Return the user without the spaces around their values, which a spreadsheet's cells often have.

        :returns: The user. The password is unchanged, since a space may be part of it.
        """
        return self.model_copy(
            update={
                "username": self.username.strip(),
                "email": self.email.strip(),
                "first_name": self.first_name.strip(),
                "last_name": self.last_name.strip(),
            }
        )


class NewUsersRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/new-users/``."""

    account_number: str = Field(..., description="The number of the account that the users join.")
    language: str = Field(..., description="The language of the new users' emails, e.g. en.")
    dry_run: bool = Field(..., description="Whether to only check the users, and save nothing.")
    users: list[NewUser] = Field(..., min_length=1, max_length=MAX_NEW_USERS, description="The users to add.")


class NewUserResult(ConsoleSessionModel):
    """What adding a user did, or would do."""

    status: Literal["new", "existing", "member", "created", "added", "refused"] = Field(
        ...,
        description=(
            "Of a check: new, for a user who will be created, or existing, for one who exists and will join the "
            "account. Of an addition: created or added. Of either: member, for one who is in the account already, "
            "or refused."
        ),
    )
    message: str = Field(..., description="Why the user was refused, in the session's language, or empty.")


class NewUsersResponse(ConsoleSessionModel):
    """The response of ``POST /api/web/account/new-users/``."""

    results: list[NewUserResult] = Field(..., description="Each user's result, in the request's order.")


class NewUserAccount(ConsoleSessionModel):
    """An account that the user may add users to."""

    account_number: str = Field(..., description="The account's number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The account's company name.")


class AdministeredAccount(NewUserAccount):
    """An account that the user may add users to, and put a new account under."""

    ancestors: list[NewUserAccount] = Field(
        ...,
        description="The accounts above it that the user may know of, nearest first, without the Smarter account. An account under it may share with any of them.",
    )


class AdministeredAccounts(ConsoleSessionModel):
    """The response of ``GET /api/web/account/administered-accounts/``: the accounts that match what the user typed."""

    accounts: list[AdministeredAccount] = Field(..., description="The accounts, by name, at most 20.")


class Region(ConsoleSessionModel):
    """A state, province or other region of a country, as ISO 3166-2 has it."""

    code: str = Field(..., description="The region's code in its country, e.g. BC.")
    name: str = Field(..., description="The region's name, e.g. British Columbia.")


class Regions(ConsoleSessionModel):
    """The response of ``GET /api/web/account/regions/``: the regions of a country."""

    regions: list[Region] = Field(..., description="The regions, by name. Some countries have none.")


class NewUsersOptions(ConsoleSessionModel):
    """The response of ``GET /api/web/account/new-users/``: what the user may do on the Add New User page."""

    account: Optional[NewUserAccount] = Field(
        ..., description="The account that the page starts with, or null if they may add users to none."
    )
    can_choose_account: bool = Field(
        ..., description="Whether there is another account that they may add users to, so that they have a choice."
    )
    can_add_superusers: bool = Field(..., description="Whether they may add superusers, as well as staff.")
    sends_password_email: bool = Field(
        ..., description="Whether new users are emailed their passwords, unless the user chooses otherwise."
    )
    max_users: int = Field(..., description="The most users that one request may have.")


class NewAccount(ConsoleSessionModel):
    """An account to create, as a row of the Add New Account page has it."""

    company_name: str = Field(..., description="The account's company name, e.g. a class's or a department's.")
    account_number: str = Field(..., description="The account number, e.g. 1234-5678-9012, or empty for a random one.")
    parent: str = Field(
        ...,
        description="The number of the account above it in its organization. Only a superuser may leave it empty, for a top-level account, directly under the Smarter account.",
    )
    share_scope: str = Field(
        ...,
        description="Whose whole subtree may read its resources: self, the number of one of its ancestors, or empty to share nothing.",
    )
    use_shared_resources: bool = Field(
        ...,
        description="Whether it, and every account under it, may use what accounts outside its own subtree share. The Smarter account's resources are always shared.",
    )
    is_active: bool = Field(
        ..., description="Whether the account is active. An inactive one's Providers answer no prompts."
    )
    country: str = Field(..., description="The ISO 3166 country code, e.g. US, or empty.")
    language: str = Field(..., description="The BCP 47 language tag, e.g. en-US, or empty.")
    timezone: str = Field(..., description="The IANA time zone, e.g. America/New_York, or empty.")
    currency: str = Field(..., description="The ISO 4217 currency code, e.g. USD, or empty.")
    phone_number: str = Field(..., description="The phone number, or empty.")
    address1: str = Field(..., description="The address's first line, or empty.")
    address2: str = Field(..., description="The address's second line, or empty.")
    city: str = Field(..., description="The city, or empty.")
    state: str = Field(..., description="The state or region, or empty.")
    postal_code: str = Field(..., description="The postal code, or empty.")

    def stripped(self) -> "NewAccount":
        """
        Return the account without the spaces around its values, which a spreadsheet's cells often have.

        :returns: The account.
        """
        values = self.model_dump()
        for name, value in values.items():
            if isinstance(value, str):
                values[name] = value.strip()
        return NewAccount(**values)


class NewAccountDefaults(ConsoleSessionModel):
    """What a new account has until the user chooses otherwise: the platform's regional settings."""

    country: str = Field(..., description="The ISO 3166 country code.")
    language: str = Field(..., description="The BCP 47 language tag.")
    timezone: str = Field(..., description="The IANA time zone.")
    currency: str = Field(..., description="The ISO 4217 currency code.")


class NewAccountsOptions(ConsoleSessionModel):
    """The response of ``GET /api/web/account/new-accounts/``: the choices on the Add New Account page."""

    everyone: Optional[NewUserAccount] = Field(
        ...,
        description="The Smarter account, for a superuser, who may share an account with the whole platform, or null.",
    )
    defaults: NewAccountDefaults = Field(..., description="The regional settings to start with.")
    countries: list[str] = Field(..., description="The ISO 3166 two-letter country codes.")
    timezones: list[str] = Field(..., description="The IANA time zones.")
    currencies: list[str] = Field(..., description="The ISO 4217 currency codes.")


class NewAccountsRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/new-accounts/``."""

    dry_run: bool = Field(..., description="Whether to only check the accounts, and save nothing.")
    accounts: list[NewAccount] = Field(
        ..., min_length=1, max_length=MAX_NEW_ACCOUNTS, description="The accounts to create."
    )


class NewAccountResult(ConsoleSessionModel):
    """What creating an account did, or would do."""

    status: Literal["new", "created", "refused"] = Field(
        ..., description="Of a check: new, for an account that can be created. Of a creation: created. Or refused."
    )
    message: str = Field(..., description="Why the account was refused, in the session's language, or empty.")
    account_number: str = Field(..., description="The account's number, or empty until a random one is chosen.")


class NewAccountsResponse(ConsoleSessionModel):
    """The response of ``POST /api/web/account/new-accounts/``."""

    results: list[NewAccountResult] = Field(..., description="Each account's result, in the request's order.")


class AccountDetail(ConsoleSessionModel):
    """The response of ``GET`` and ``POST /api/web/account/account-editor/``: an account, as the Account page shows it."""

    account: NewAccount = Field(
        ...,
        description="The account's values. Its shareScope is 'unchanged' for a choice that the user couldn't make themselves.",
    )
    locked_fields: list[str] = Field(
        ..., description="The fields that the user may not change, by their camelCase names."
    )
    parent_label: str = Field(
        ..., description="What to show for a parent that the user may not know of, whose number is empty, or empty."
    )
    share_scope_label: str = Field(
        ..., description="What to call the choice 'unchanged', in the session's language, or empty."
    )
    note: str = Field(
        ...,
        description="Why the user may change little or nothing of the account, in the session's language, or empty.",
    )
    can_add_users: bool = Field(..., description="Whether the user administers the account's users.")


class SharedResourceInUse(ConsoleSessionModel):
    """A resource that another account shares, and what uses it in an account and those under it."""

    kind: str = Field(..., description="Its SAM kind, e.g. Guardrail.")
    name: str = Field(..., description="Its name, or empty if the user may not read it.")
    used_by: list[str] = Field(
        ...,
        description="The kind and name of each resource that uses it, e.g. LLMClient hr_helper, that the user may know of.",
    )
    other_uses: int = Field(..., description="How many others use it.")
    stops: bool = Field(
        ..., description="Whether they stop working with it when it is no longer shared. The others keep it."
    )


class SharedResourcesInUse(ConsoleSessionModel):
    """The response of ``GET /api/web/account/shared-in-use/``: what turning useSharedResources off would unshare."""

    resources: list[SharedResourceInUse] = Field(..., description="The shared resources in use, those that stop first.")


class SharingAccount(ConsoleSessionModel):
    """An account in the diagram of what another one's sharing settings result in."""

    account_number: str = Field(..., description="The account's number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The account's company name.")
    is_platform: bool = Field(..., description="Whether it is the Smarter account, which shares with every account.")
    is_above: bool = Field(..., description="Whether it is above the account that the diagram is about.")
    refused_by: str = Field(
        ...,
        description="Of a refused account: the name of the one whose useSharedResources is off, which may be itself. Empty if the user may not know of it.",
    )


class SharingGroup(ConsoleSessionModel):
    """Accounts between which and another one sharing does the same."""

    accounts: list[SharingAccount] = Field(..., description="The first of those that the user may know of, at most 5.")
    more: int = Field(..., description="How many more there are that the user may know of.")
    has_hidden: bool = Field(..., description="Whether there are others, that the user may not know of.")


class SharingSide(ConsoleSessionModel):
    """One side of the diagram: whose resources an account can use, or who can use its own."""

    shared: SharingGroup = Field(..., description="Those that share, and whose resources can be used.")
    refused: SharingGroup = Field(
        ..., description="Those where resources are shared, but a useSharedResources that is off refuses them."
    )
    unshared: SharingGroup = Field(
        ..., description="The others in the same organization, that the user may know of: nothing is shared."
    )


class SharingMap(ConsoleSessionModel):
    """The response of ``GET /api/web/account/sharing-map/``: what an account's sharing settings result in."""

    uses: SharingSide = Field(..., description="Whose resources the account can use, besides its own.")
    used_by: SharingSide = Field(..., description="Which accounts can use the account's resources.")


class PermissionScope(ConsoleSessionModel):
    """The accounts in which a user has a permission."""

    is_everywhere: bool = Field(..., description="Whether it is every account on the platform: a superuser's.")
    accounts: list[NewUserAccount] = Field(
        ..., description="The first of the accounts that the signed-in user may know of, at most 5."
    )
    more: int = Field(..., description="How many more there are that the signed-in user may know of.")
    has_hidden: bool = Field(..., description="Whether there are others, that the signed-in user may not know of.")


class UserPermission(ConsoleSessionModel):
    """One thing that a user may, or may not, do, in the diagram of their permissions."""

    kind: Literal[
        "own_resources",
        "shared_resources",
        "manage_resources",
        "manage_users",
        "manage_accounts",
        "django_admin",
        "everything",
    ] = Field(
        ...,
        description=(
            "What it is: use their own resources, use those that other accounts share with theirs, manage every "
            "resource of an account, add and change users, change the settings of the accounts under theirs, open the "
            "Django admin site, or read and change everything."
        ),
    )
    state: Literal["granted", "blocked", "denied"] = Field(
        ...,
        description="Granted; blocked, because the user may not sign in; or denied, by their role and switches.",
    )
    reason: Literal[
        "member",
        "superuser",
        "staff",
        "account_admin",
        "inactive",
        "none",
        "needs_admin",
        "needs_staff",
        "needs_superuser",
    ] = Field(
        ...,
        description=(
            "Why: what grants it (member, superuser, staff, account_admin), what blocks it (inactive), or what "
            "denies it: nothing to grant (none), or the setting that it needs (needs_admin, needs_staff, "
            "needs_superuser)."
        ),
    )
    scope: PermissionScope = Field(..., description="The accounts where it is granted, or would be.")


class PermissionAccount(ConsoleSessionModel):
    """An account that a user belongs to, in the diagram of their permissions."""

    account_number: str = Field(..., description="The account number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The company name.")
    is_shown: bool = Field(..., description="Whether it is the account whose settings the form has.")
    is_active: bool = Field(..., description="Whether the account is active.")
    administers: Literal["superuser", "staff", "account_admin", "no"] = Field(
        ..., description="Whether the user manages every resource in it, and why: their role, or Account admin."
    )
    is_test: bool = Field(..., description="Whether the user is a test user in it.")


class UserPermissionMap(ConsoleSessionModel):
    """The response of ``GET /api/web/account/user-permission-map/``: what a user's permission settings result in."""

    accounts: list[PermissionAccount] = Field(
        ..., description="The accounts that the user belongs to, of those that the signed-in user administers, by name."
    )
    hidden_accounts: int = Field(..., description="How many other accounts the user belongs to.")
    permissions: list[UserPermission] = Field(..., description="What the user may and may not do, one of each kind.")


class ExistingUser(ConsoleSessionModel):
    """A user's values, as the Users page's form has them.

    The last three are about the user's place in one account.
    """

    username: str = Field(..., description="The username, which never changes.")
    email: str = Field(..., description="The email address.")
    first_name: str = Field(..., description="The first name.")
    last_name: str = Field(..., description="The last name.")
    password: str = Field(
        ..., repr=False, description="A new password, or empty to keep the user's own. Always empty in a response."
    )
    role: Literal["user", "staff", "superuser"] = Field(..., description="What the user may do.")
    is_active: bool = Field(..., description="Whether the user can sign in.")
    language: str = Field(..., description="The language of the emails that the account sends them, e.g. en.")
    is_account_admin: bool = Field(..., description="Whether the user administers the account, and only this one.")
    is_test: bool = Field(
        ..., description="Whether the user is for tests: they get no emails, and the platform's unit tests delete them."
    )

    def stripped(self) -> "ExistingUser":
        """
        Return the user without the spaces around their values.

        :returns: The user. The password is unchanged, since a space may be part of it.
        """
        return self.model_copy(
            update={
                "username": self.username.strip(),
                "email": self.email.strip(),
                "first_name": self.first_name.strip(),
                "last_name": self.last_name.strip(),
            }
        )


class UserAccount(ConsoleSessionModel):
    """An account that a user belongs to, as the Users page lists it."""

    account_number: str = Field(..., description="The account number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The company name.")
    is_active: bool = Field(
        ..., description="Whether the account is active. An inactive one's Providers answer no prompts."
    )


class UserDetail(ConsoleSessionModel):
    """The response of ``GET`` and ``POST /api/web/account/user-editor/``: a user, as the Users page shows them."""

    id: int = Field(..., description="The user's id.")
    user: ExistingUser = Field(..., description="The user's values.")
    account: Optional[NewUserAccount] = Field(
        ..., description="The account that the last three values are about, or null for a user who has none."
    )
    accounts: list[UserAccount] = Field(
        ..., description="The accounts that the user belongs to, of those that the signed-in user administers, by name."
    )
    can_add_accounts: bool = Field(
        ..., description="Whether there is another account that the signed-in user may add the user to."
    )
    can_remove_accounts: bool = Field(
        ...,
        description="Whether the signed-in user may remove the user from an account. Never from their only one.",
    )
    locked_fields: list[str] = Field(
        ..., description="The fields that the signed-in user may not change, by their camelCase names."
    )
    is_self: bool = Field(..., description="Whether it is the signed-in user.")
    can_make_superuser: bool = Field(..., description="Whether the signed-in user may make the user a superuser.")


class SaveUserRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/user-editor/``."""

    id: int = Field(..., description="The user's id.")
    account_number: str = Field(
        ..., description="The number of the account that the last three values are about, or empty for none."
    )
    user: ExistingUser = Field(..., description="The user's values. Those that didn't change are left alone.")


class OwnedResourceCount(ConsoleSessionModel):
    """How many resources of one kind a user owns in an account."""

    name: str = Field(..., description="The kind's plural name, e.g. Secrets.")
    count: int = Field(..., description="How many.")


class LeavingAccount(ConsoleSessionModel):
    """The response of ``GET /api/web/account/user-accounts/``: what removing a user from an account would do."""

    refusal: str = Field(
        ..., description="Why the user can't be removed from the account, in the session's language, or empty."
    )
    owned: list[OwnedResourceCount] = Field(
        ..., description="What the user owns in the account, which is deleted with their place in it."
    )


class ChangeUserAccountRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/user-accounts/``, which answers with a UserDetail."""

    id: int = Field(..., description="The user's id.")
    account_number: str = Field(..., description="The number of the account to add them to, or remove them from.")
    action: Literal["add", "remove"] = Field(..., description="Whether to add or remove them.")
    delete_owned: bool = Field(
        ...,
        description="Whether to delete what the user owns in the account. Without it, removing one who owns something is refused.",
    )
    shown_account_number: str = Field(
        ..., description="The number of the account whose settings the page shows, for the response, or empty."
    )


class FindUsersRequest(ConsoleSessionModel):
    """The body of ``POST /api/web/account/find-users/``.

    A POST, so that names and addresses stay out of urls.
    """

    text: str = Field(..., description="Part of a name, a username or an email address, or several, e.g. ada love.")


class FoundUser(ConsoleSessionModel):
    """A user that the Users page suggests."""

    id: int = Field(..., description="The user's id.")
    username: str = Field(..., description="The username.")
    email: str = Field(..., description="The email address, or empty.")
    name: str = Field(..., description="The first and last name, or empty.")


class FoundUsers(ConsoleSessionModel):
    """The response of ``POST /api/web/account/find-users/``: the users that match what the user typed."""

    users: list[FoundUser] = Field(..., description="The users, by name, at most 20.")


REQUEST_MODELS = (
    SignInRequest,
    SignUpRequest,
    ActivationResendRequest,
    PasswordResetRequest,
    NewPasswordRequest,
    NewAccountsRequest,
    NewUsersRequest,
    FindUsersRequest,
    SaveUserRequest,
    ChangeUserAccountRequest,
)
"""What the console sends."""

RESPONSE_MODELS = (
    AccountMessage,
    AccountErrors,
    AccountDetail,
    AdministeredAccounts,
    FoundUsers,
    LeavingAccount,
    NewAccountsOptions,
    NewAccountsResponse,
    NewUsersOptions,
    NewUsersResponse,
    Regions,
    SharedResourcesInUse,
    SharingMap,
    UserDetail,
    UserPermissionMap,
)
"""What the views send, besides the console session."""

__all__ = [
    "AccountDetail",
    "AccountErrors",
    "ActivationResendRequest",
    "AccountMessage",
    "AdministeredAccount",
    "AdministeredAccounts",
    "ChangeUserAccountRequest",
    "ExistingUser",
    "FindUsersRequest",
    "FoundUser",
    "FoundUsers",
    "LeavingAccount",
    "NewAccount",
    "NewAccountDefaults",
    "NewAccountResult",
    "NewAccountsOptions",
    "NewAccountsRequest",
    "NewAccountsResponse",
    "NewPasswordRequest",
    "NewUser",
    "NewUserAccount",
    "NewUserResult",
    "NewUsersOptions",
    "NewUsersRequest",
    "NewUsersResponse",
    "OwnedResourceCount",
    "PasswordResetRequest",
    "PermissionAccount",
    "PermissionScope",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "Region",
    "Regions",
    "SharedResourceInUse",
    "SharedResourcesInUse",
    "SaveUserRequest",
    "SharingAccount",
    "SharingGroup",
    "SharingMap",
    "SharingSide",
    "SignInRequest",
    "SignUpRequest",
    "UserAccount",
    "UserDetail",
    "UserPermission",
    "UserPermissionMap",
]
