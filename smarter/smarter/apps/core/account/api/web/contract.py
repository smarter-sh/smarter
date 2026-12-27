"""
The contract of the web console's account api, ``/api/web/account/``: its requests and responses, as Pydantic models.

The Django views validate and build the JSON with these models, and the web console generates its TypeScript types
from them, so the two can't disagree. The models are part of the console's schema, ``console-session.schema.json``:
see :func:`smarter.apps.backoffice.console.session.contract.contract_schema`. The JSON is camelCase, and a field that
a model doesn't define is refused.

**What it provides**

- **Signing in**, for :mod:`~smarter.apps.core.account.api.web.views`: the bodies of the requests, from
  :class:`SignInRequest` to :class:`NewPasswordRequest`. The requests that start or end a session, which are signing
  in, signing out and activating an account, return the new
  :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`. The others return an
  :class:`AccountMessage`.
- **Errors**: every endpoint here returns an :class:`AccountErrors` for a request that it refuses.
- **The Add New User page**, for :mod:`~smarter.apps.core.account.api.web.new_users`: :class:`NewUsersOptions`,
  :class:`NewUsersRequest` and :class:`NewUsersResponse`.
- **The Add New Account page**, for :mod:`~smarter.apps.core.account.api.web.new_accounts`:
  :class:`NewAccountsOptions`, :class:`NewAccountsRequest` and :class:`NewAccountsResponse`, with the :class:`Regions`
  of :mod:`~smarter.apps.core.account.api.web.regions`.
- **The Account page**: :class:`AccountDetail` and :class:`SharedResourcesInUse`, for
  :mod:`~smarter.apps.core.account.api.web.account_editor`, and :class:`SharingMap`, for
  :mod:`~smarter.apps.core.account.api.web.sharing_map`.
- **The Users page**: :class:`FoundUsers`, :class:`UserDetail` and :class:`SaveUserRequest`, for
  :mod:`~smarter.apps.core.account.api.web.user_editor`; :class:`LeavingAccount` and
  :class:`ChangeUserAccountRequest`, for :mod:`~smarter.apps.core.account.api.web.user_accounts`; and
  :class:`UserPermissionMap`, for :mod:`~smarter.apps.core.account.api.web.user_permission_map`.
- **All of these pages**: :class:`AdministeredAccounts`, for
  :mod:`~smarter.apps.core.account.api.web.administered_accounts`.

A model that the console sends or receives as a whole must be in :data:`REQUEST_MODELS` or :data:`RESPONSE_MODELS`.
The models that it contains are included in the schema with it.
"""

from typing import Literal, Optional

from pydantic import Field

from smarter.apps.core.account.const import MAX_NEW_ACCOUNTS, MAX_NEW_USERS
from smarter.apps.core.platform.console.contract import ConsoleSessionModel


class SignInRequest(ConsoleSessionModel):
    """
    The credentials with which a user signs in to the web console: the body of ``POST /api/web/account/login/``.

    The sign-in page sends it, and receives the console's new session. An unknown ``email`` and a wrong ``password``
    get the same answer, an ``AccountErrors`` with the status ``400``, so that nobody can find out which addresses
    have accounts. The answer to the right password of an account that hasn't been activated is ``403``.
    """

    email: str = Field(..., description="The email address.")
    password: str = Field(..., description="The password.")


class SignUpRequest(ConsoleSessionModel):
    """
    The email address and password with which a visitor creates a user: the body of ``POST /api/web/account/register/``.

    The sign-up page sends it. The new user is inactive until they follow the link that Smarter emails to ``email``,
    which is also their username. If Smarter refuses a value, the ``fieldErrors`` of the ``AccountErrors`` have the
    reasons under ``email`` and ``password``. The endpoint answers ``404`` on a platform that doesn't allow visitors
    to sign up.
    """

    email: str = Field(..., description="The email address, which is also the username.")
    password: str = Field(..., description="The password, which Django's password validators must accept.")


class PasswordResetRequest(ConsoleSessionModel):
    """
    A request for a password reset link: the body of ``POST /api/web/account/password-reset-request/``.

    The Forgot Password page sends it, with the ``email`` address of the user who can't sign in. The answer is the
    same ``AccountMessage`` whether or not a user has the address, so it doesn't mean that an email was sent. The link
    in the email leads to a page that sends a ``NewPasswordRequest``.
    """

    email: str = Field(..., description="The email address to send the link to.")


class ActivationResendRequest(ConsoleSessionModel):
    """
    A request for a new activation link: the body of ``POST /api/web/account/activation-resend/``.

    It is for a user who signed up, and whose first link expired or got lost. ``email`` is the address with which they
    signed up. The answer is the same ``AccountMessage`` whether or not an email was sent. None is sent if no inactive
    user has the address, or if the user must wait for an administrator, as one who signed up with a social login
    does.
    """

    email: str = Field(..., description="The email address to send a new activation link to.")


class NewPasswordRequest(ConsoleSessionModel):
    """
    A new password for the user of a reset link: the body of ``POST /api/web/account/password-reset/<uidb64>/<token>/``.

    The page that a password reset link opens sends it. The link's two parts, in the URL, say whose password it is.
    The request is refused if ``password`` and ``passwordConfirm`` differ, or if the password is too weak. Afterwards,
    the link no longer works, and the user signs in with the new password.
    """

    password: str = Field(..., description="The new password, which Django's password validators must accept.")
    password_confirm: str = Field(..., description="The new password again.")


class AccountMessage(ConsoleSessionModel):
    """
    The response to a request that succeeded, when the only result to report is a message for the user.

    Signing up, requesting an activation or a password reset link, and checking and using a reset link return it.
    ``detail`` is a sentence in the language of the session, which the web console shows as it is. For a requested
    link, it doesn't say whether an email was sent.
    """

    detail: str = Field(..., description="What happened, in the session's language.")


class AccountErrors(ConsoleSessionModel):
    """
    The response to a request that was refused: why, for the form as a whole and for each of its fields.

    Every endpoint of the account api returns it with an error status, such as ``400`` for a value that isn't
    accepted, ``403`` for something that the user may not do, or ``429`` for too many attempts. The messages are in
    the language of the session, and the web console shows them as they are.

    **Fields**

    - ``detail``: the reason, which is shown above the form. It is always present.
    - ``fieldErrors``: the messages about single fields, which are shown beside them, e.g.
      ``{"password": ["This password is too common."]}``. The keys are the camelCase names of the fields in the
      request. It is empty when no field in particular is to blame.
    """

    detail: str = Field(..., description="Why, for the whole form, in the session's language.")
    field_errors: dict[str, list[str]] = Field(
        ...,
        description="The messages of each field that was refused, by its camelCase name; empty when none was.",
    )


class NewUser(ConsoleSessionModel):
    """
    A person to add to an account, such as a student who joins a class: one row of the Add New User page.

    A user is a person who signs in to Smarter, and an account is a group, such as a company or a class section. One
    user can belong to several accounts, so adding someone to an account doesn't always create a user.

    The web console's page sends them as the ``users`` of a ``NewUsersRequest``, and receives a ``NewUserResult`` for
    each. Someone who has a user already is recognized by their ``username`` and ``email`` together. They join the
    account and keep their name, password and role. If only one of the two belongs to an existing user, the row is
    refused.

    **Fields**

    - ``password``: the user's first password. If it is empty, Smarter sets a random one, and the user can choose
      their own with Forgot Password. It is ignored for an existing user.
    - ``role``: what the user may do on the platform. ``user`` is an ordinary user, ``staff`` manages the users and
      resources of the accounts to which they belong, and ``superuser`` manages everything. Only a superuser may add a
      superuser. A row that asks for a higher role than an existing user has is refused.
    - ``isAccountAdmin``: whether the user manages all of this account's resources. It gives them nothing in their
      other accounts, and applies to an existing user too.
    - ``isTest``: whether the user exists only for tests. They get no emails, and the platform's unit tests delete
      them. It applies to an existing user too.
    - ``sendPasswordEmail``: whether to email a new user their password.
    """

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
        Return the user without spaces around the values, which cells that are pasted from a spreadsheet often have.

        :returns: The user. The password is unchanged, because a space may be part of it.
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
    """
    The people to add to an account: the body of ``POST /api/web/account/new-users/``.

    The web console's Add New User page sends it twice: first with ``dryRun``, to show what would happen to each row,
    and then without it, to add them. The response is a ``NewUsersResponse``. A row that is refused doesn't prevent
    the others from being added.

    **Fields**

    - ``accountNumber``: the account that they join. The signed-in user must be allowed to add users to it, or the
      response is ``404``.
    - ``language``: the language in which new users get their emails, as a code such as ``en``.
    - ``dryRun``: whether to only check the rows. Nothing is saved, and no email is sent.
    - ``users``: from 1 to 50 users.
    """

    account_number: str = Field(..., description="The number of the account that the users join.")
    language: str = Field(..., description="The language of the new users' emails, e.g. en.")
    dry_run: bool = Field(..., description="Whether to only check the users, and save nothing.")
    users: list[NewUser] = Field(..., min_length=1, max_length=MAX_NEW_USERS, description="The users to add.")


class NewUserResult(ConsoleSessionModel):
    """
    What happened, or would happen, to one row of a request to add users to an account.

    A ``NewUsersResponse`` has one for each ``NewUser`` of the request, in the same order.

    **Fields**

    - ``status``: the answer to a check (``dryRun``) is ``new`` for someone who has no user yet, or ``existing`` for a
      user who would join the account. The answer to an addition is ``created`` or ``added``, for the same two cases.
      Either can also be ``member``, for a user who is in the account already and for whom nothing changes, or
      ``refused``.
    - ``message``: why the row was refused, in the language of the session. It is empty for any other status.
    """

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
    """
    The outcome of a request to add users to an account: the response of ``POST /api/web/account/new-users/``.

    ``results`` has one ``NewUserResult`` for each user of the ``NewUsersRequest``, in the same order. The HTTP status
    is ``200`` even if every row was refused, so a client must read each result to know who was added.
    """

    results: list[NewUserResult] = Field(..., description="Each user's result, in the request's order.")


class NewUserAccount(ConsoleSessionModel):
    """
    An account, as the web console displays it: its number and its name.

    An account is a group of users who belong together: a company, a functional area such as Human Resources, a class
    section, or any other organizational unit. ``name`` is the name of that group, e.g. ``Biology 101, Section 2``.

    The console's pages for accounts and users use it wherever they name an account, for example as a suggestion, or
    as the account whose settings a page shows. ``accountNumber``, such as ``1234-5678-9012``, identifies the account
    in later requests. An account that the signed-in user may not know of is never sent.
    """

    account_number: str = Field(..., description="The account's number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The account's company name.")


class AdministeredAccount(NewUserAccount):
    """
    An account that the web console suggests as the user types: its number, its name and the accounts above it.

    An ``AdministeredAccounts`` response has them. The Users pages use one as the account whose users to show or to
    add to, and the Add New Account page as the parent of a new account.

    ``ancestors`` tells accounts with similar names apart, and gives the choices for sharing: a new account under this
    one may share its resources with any of them. They are ordered from the parent upwards. The list has only the
    accounts that the signed-in user administers, and never the Smarter account, which is above every account.
    """

    ancestors: list[NewUserAccount] = Field(
        ...,
        description="The accounts above it that the user may know of, nearest first, without the Smarter account. An account under it may share with any of them.",
    )


class AdministeredAccounts(ConsoleSessionModel):
    """
    The accounts that match what a user typed: the response of ``GET /api/web/account/administered-accounts/``.

    The web console's pages for accounts and users request it while the user types part of a company name, or the
    start of an account number. It has at most 20 accounts, by name. If there are more, the user narrows the search by
    typing more. It is empty if nothing matches among the accounts that the user administers.
    """

    accounts: list[AdministeredAccount] = Field(..., description="The accounts, by name, at most 20.")


class Region(ConsoleSessionModel):
    """
    A state, province or other region of a country, which the Add New Account page suggests for an address.

    ``name``, such as ``British Columbia``, is what the page enters in the account's ``state``. ``code`` is the
    region's code in the ISO 3166-2 standard without the country's prefix, e.g. ``BC``. A ``Regions`` response
    contains the regions of one country.
    """

    code: str = Field(..., description="The region's code in its country, e.g. BC.")
    name: str = Field(..., description="The region's name, e.g. British Columbia.")


class Regions(ConsoleSessionModel):
    """
    The regions of a country: the response of ``GET /api/web/account/regions/``.

    The Add New Account page requests it when the user chooses a country, and suggests the ``regions`` for the State
    or region field. The list is empty for a country that has no regions, and for an unknown country code. The regions
    are only suggestions: an account accepts any text as its ``state``.
    """

    regions: list[Region] = Field(..., description="The regions, by name. Some countries have none.")


class NewUsersOptions(ConsoleSessionModel):
    """
    What the signed-in user may do on the Add New User page: the response of ``GET /api/web/account/new-users/``.

    The page requests it when it opens, and shows only the choices that the user has.

    **Fields**

    - ``account``: the account with which the page starts: the one that a link named, or else the first to which the
      user may add users. It is null if there is none.
    - ``canChooseAccount``: whether the user may add users to more than one account.
    - ``canAddSuperusers``: whether the user may add superusers. Only a superuser may.
    - ``sendsPasswordEmail``: the initial value of a new user's ``sendPasswordEmail``, which an operator sets for the
      platform.
    - ``maxUsers``: the largest number of users in one ``NewUsersRequest``. The page splits a longer list into several
      requests.
    """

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
    """
    The settings of an account, which is a group of users who belong together, whatever that group is in practice.

    An account can stand for a company, a functional area such as Finance, a class section with its students and
    instructor, or any other organizational unit, such as a research lab. Users join it, and what they create there
    stays separate from their other accounts. Accounts form a tree: a university can have an account above those of
    its departments, which can have accounts for their courses. The tree, and the settings here, decide which accounts
    can use each other's resources.

    The web console sends it in a ``NewAccountsRequest`` to create an account, and by itself to
    ``POST /api/web/account/account-editor/`` to change one. It receives it in an ``AccountDetail``. Every field must
    be present, and a text that isn't known is empty.

    **Fields**

    - ``companyName``: the name of whatever the account stands for, e.g. ``Acme Corp`` or ``Biology 101, Section 2``.
      No two accounts can have the same one.
    - ``accountNumber``: for a new account, the number that it gets, or empty for a random one. For an existing
      account, it says which one to change, because a number never changes.
    - ``parent``: the number of the account above it. It is empty for a top-level account, which only a superuser may
      create, because its owner is billed for its usage.
    - ``shareScope``: who may use the account's resources besides its own users. It is empty for nobody; ``self`` for
      the accounts under it; or the number of an account above it, for all of the accounts under that one. In an
      ``AccountDetail``, it can also be ``unchanged``, for a choice that the user couldn't make themselves.
    - ``useSharedResources``: whether the account, and those under it, may use what other accounts share with them. If
      it is false, they can use only resources from this account downwards, and those of the Smarter account.
    - ``isActive``: whether the account is active. The Providers of an inactive account answer no prompts.
    - ``country``, ``language``, ``timezone`` and ``currency``: standard codes, e.g. ``US``, ``en-US``,
      ``America/New_York`` and ``USD``.
    """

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
        Return the account without spaces around its values, which cells that are pasted from a spreadsheet often have.

        :returns: The account.
        """
        values = self.model_dump()
        for name, value in values.items():
            if isinstance(value, str):
                values[name] = value.strip()
        return NewAccount(**values)


class NewAccountDefaults(ConsoleSessionModel):
    """
    The regional settings with which a new account starts on the Add New Account page, until the user chooses others.

    They are the ``defaults`` of a ``NewAccountsOptions``. The time zone is that of the platform's servers, and the
    language is the web console's default. The page replaces ``country`` and ``currency`` with those of the user's
    browser. The values are standard codes, e.g. ``US``, ``en-us``, ``America/Chicago`` and ``USD``.
    """

    country: str = Field(..., description="The ISO 3166 country code.")
    language: str = Field(..., description="The BCP 47 language tag.")
    timezone: str = Field(..., description="The IANA time zone.")
    currency: str = Field(..., description="The ISO 4217 currency code.")


class NewAccountsOptions(ConsoleSessionModel):
    """
    The choices on the Add New Account page: the response of ``GET /api/web/account/new-accounts/``.

    The page requests it when it opens. It doesn't list the accounts under which a new one can be created, because
    there may be thousands: the page searches for them with ``GET /api/web/account/administered-accounts/``.

    **Fields**

    - ``everyone``: the Smarter account, which stands for every account on the platform when it is chosen as a
      ``shareScope``. It is null for a user who isn't a superuser, because only a superuser may share an account's
      resources with everyone.
    - ``defaults``: the regional settings with which a new account starts.
    - ``countries``, ``timezones`` and ``currencies``: the codes that an account may have for its settings.
    """

    everyone: Optional[NewUserAccount] = Field(
        ...,
        description="The Smarter account, for a superuser, who may share an account with the whole platform, or null.",
    )
    defaults: NewAccountDefaults = Field(..., description="The regional settings to start with.")
    countries: list[str] = Field(..., description="The ISO 3166 two-letter country codes.")
    timezones: list[str] = Field(..., description="The IANA time zones.")
    currencies: list[str] = Field(..., description="The ISO 4217 currency codes.")


class NewAccountsRequest(ConsoleSessionModel):
    """
    The accounts to create: the body of ``POST /api/web/account/new-accounts/``.

    The web console's Add New Account page sends it twice: first with ``dryRun``, to show which accounts would be
    refused, and then without it, to create them. The response is a ``NewAccountsResponse``. ``accounts`` has from 1
    to 50 accounts, each of which is created by itself, so one that is refused doesn't prevent the others from being
    created. A staff user becomes the administrator of the accounts that they create.
    """

    dry_run: bool = Field(..., description="Whether to only check the accounts, and save nothing.")
    accounts: list[NewAccount] = Field(
        ..., min_length=1, max_length=MAX_NEW_ACCOUNTS, description="The accounts to create."
    )


class NewAccountResult(ConsoleSessionModel):
    """
    What happened, or would happen, to one account of a request to create accounts.

    A ``NewAccountsResponse`` has one for each ``NewAccount`` of the request, in the same order.

    **Fields**

    - ``status``: ``new`` if a check (``dryRun``) found that the account can be created, ``created`` if it was, or
      ``refused``.
    - ``message``: why the account was refused, in the language of the session. It is empty for any other status.
    - ``accountNumber``: the account's number. A random number is chosen only when the account is created, so until
      then it is empty for an account without one.
    """

    status: Literal["new", "created", "refused"] = Field(
        ..., description="Of a check: new, for an account that can be created. Of a creation: created. Or refused."
    )
    message: str = Field(..., description="Why the account was refused, in the session's language, or empty.")
    account_number: str = Field(..., description="The account's number, or empty until a random one is chosen.")


class NewAccountsResponse(ConsoleSessionModel):
    """
    The outcome of a request to create accounts: the response of ``POST /api/web/account/new-accounts/``.

    ``results`` has one ``NewAccountResult`` for each account of the ``NewAccountsRequest``, in the same order. The
    HTTP status is ``200`` even if every account was refused, so a client must read each result to know which accounts
    were created.
    """

    results: list[NewAccountResult] = Field(..., description="Each account's result, in the request's order.")


class AccountDetail(ConsoleSessionModel):
    """
    An account, and what the signed-in user may change of it: the response of ``/api/web/account/account-editor/``.

    Someone who administers a department, for example, may be allowed to change the accounts of its courses, but not
    the department's own.

    The web console's Account page requests it with ``GET`` to show an account, and receives it again from the
    ``POST`` that saves one, with the values as they were saved. A staff user can open an account and yet be allowed
    to change little or nothing of it.

    **Fields**

    - ``account``: the account's values. Its ``parent`` is empty if the user doesn't administer that account, even if
      it isn't a top-level account: ``parentLabel`` then says so.
    - ``lockedFields``: the camelCase names of the fields that the user may not change. The server refuses a request
      that changes one of them.
    - ``parentLabel``: the text to show instead of a parent that the user couldn't choose. It is empty otherwise.
    - ``shareScopeLabel``: the text that describes a ``shareScope`` of ``unchanged``. It is empty otherwise.
    - ``note``: why the user may change little or nothing. It is empty if they may change the account.
    - ``canAddUsers``: whether the user may add users to the account.
    """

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
    """
    A resource that another account shares, and what uses it in the account that may stop using shared resources.

    A ``SharedResourcesInUse`` response has one for each such resource, or two if some of its uses stop and others
    don't. The names are only those that the signed-in user may know. The others are left empty or counted.

    **Fields**

    - ``kind`` and ``name``: the shared resource, e.g. a Guardrail. ``name`` is empty if the user may not read the
      resource.
    - ``usedBy``: the kind and name of each resource that uses it, e.g. ``LLMClient hr_helper``.
    - ``otherUses``: how many more resources use it, whose names the user may not know.
    - ``stops``: whether the resources that use it stop working when it is no longer shared. If it is false, they were
      linked to it earlier, and keep using it.
    """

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
    """
    The shared resources that an account uses: the response of ``GET /api/web/account/shared-in-use/``.

    The Account page requests it when the user turns ``useSharedResources`` off, and shows it as a warning before they
    save, because the account would no longer be able to use them. ``resources`` has what the account and the accounts
    under it use, because the setting applies to all of them. Those that would stop working come first. It is empty if
    nothing would be affected.
    """

    resources: list[SharedResourceInUse] = Field(..., description="The shared resources in use, those that stop first.")


class SharingAccount(ConsoleSessionModel):
    """
    An account in the sharing diagram, beside the account whose sharing settings the user is changing.

    The ``accounts`` of a ``SharingGroup`` are these. The group says whether resources are shared, and in which
    direction.

    **Fields**

    - ``accountNumber`` and ``name``: the account's number, e.g. ``1234-5678-9012``, and its company name.
    - ``isPlatform``: whether it is the Smarter account, whose resources every account can use.
    - ``isAbove``: whether it is above the account that the diagram is about, in the account tree.
    - ``refusedBy``: for an account of a ``refused`` group, the name of the account whose ``useSharedResources`` is
      off and therefore refuses shared resources. That is the account that would use them, or one above it. It is
      empty if the user may not know its name.
    """

    account_number: str = Field(..., description="The account's number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The account's company name.")
    is_platform: bool = Field(..., description="Whether it is the Smarter account, which shares with every account.")
    is_above: bool = Field(..., description="Whether it is above the account that the diagram is about.")
    refused_by: str = Field(
        ...,
        description="Of a refused account: the name of the one whose useSharedResources is off, which may be itself. Empty if the user may not know of it.",
    )


class SharingGroup(ConsoleSessionModel):
    """
    Accounts of the sharing diagram that have the same relation to the account that the diagram is about.

    A ``SharingSide`` has three groups. A group names only the first accounts, so that a diagram stays readable on a
    platform with many.

    **Fields**

    - ``accounts``: at most 5 accounts, the Smarter account first, and then those highest in the account tree.
    - ``more``: how many others there are that the user may know of.
    - ``hasHidden``: whether there are also accounts that the user may not know of. Their number isn't given.
    """

    accounts: list[SharingAccount] = Field(..., description="The first of those that the user may know of, at most 5.")
    more: int = Field(..., description="How many more there are that the user may know of.")
    has_hidden: bool = Field(..., description="Whether there are others, that the user may not know of.")


class SharingSide(ConsoleSessionModel):
    """
    One half of the sharing diagram: the accounts whose resources an account can use, or those that can use its own.

    A ``SharingMap`` has two. Each sorts the other accounts into three groups:

    - ``shared``: resources are shared, and can be used.
    - ``refused``: resources are offered, but can't be used, because the account that would use them, or one above it,
      has turned ``useSharedResources`` off.
    - ``unshared``: the account is in the same organization, but nothing is shared. The accounts that the user may not
      know of are left out of this group without a mention, so its ``hasHidden`` is always false.
    """

    shared: SharingGroup = Field(..., description="Those that share, and whose resources can be used.")
    refused: SharingGroup = Field(
        ..., description="Those where resources are shared, but a useSharedResources that is off refuses them."
    )
    unshared: SharingGroup = Field(
        ..., description="The others in the same organization, that the user may know of: nothing is shared."
    )


class SharingMap(ConsoleSessionModel):
    """
    The effect of an account's sharing settings: the response of ``GET /api/web/account/sharing-map/``.

    The Account and Add New Account pages draw it as a diagram, and request it again whenever the user changes the
    ``parent``, the ``shareScope`` or ``useSharedResources`` in the form. The settings don't need to be saved, and the
    request saves nothing.

    ``uses`` has the accounts whose resources the account could use, besides its own. ``usedBy`` has the accounts that
    could use its resources.
    """

    uses: SharingSide = Field(..., description="Whose resources the account can use, besides its own.")
    used_by: SharingSide = Field(..., description="Which accounts can use the account's resources.")


class PermissionScope(ConsoleSessionModel):
    """
    The accounts to which one of a user's permissions applies, in the permissions diagram of the Users page.

    It is the ``scope`` of a ``UserPermission``. The accounts are named for the signed-in user who looks at the
    diagram, so any that they may not open are left out.

    **Fields**

    - ``isEverywhere``: whether the permission applies to every account on the platform, as a superuser's do. The
      other fields then name none.
    - ``accounts``: at most 5 accounts, the Smarter account first and then by name. It is empty for a permission that
      is denied, or that has nothing to do with accounts, such as opening the Django admin site.
    - ``more``: how many others there are that the signed-in user may know of.
    - ``hasHidden``: whether there are also accounts that the signed-in user may not know of. Their number isn't
      given.
    """

    is_everywhere: bool = Field(..., description="Whether it is every account on the platform: a superuser's.")
    accounts: list[NewUserAccount] = Field(
        ..., description="The first of the accounts that the signed-in user may know of, at most 5."
    )
    more: int = Field(..., description="How many more there are that the signed-in user may know of.")
    has_hidden: bool = Field(..., description="Whether there are others, that the signed-in user may not know of.")


class UserPermission(ConsoleSessionModel):
    """
    One thing that a user may or may not do, such as managing the users of an account, with the reason.

    A ``UserPermissionMap`` has one of each ``kind``. The Users page draws them as a diagram, which shows an
    administrator what a user's role and settings amount to.

    **Fields**

    - ``kind``: what the user may do. ``own_resources`` is to use their own resources, and ``shared_resources`` those
      that other accounts share with theirs. ``manage_resources`` is to manage every resource of an account,
      ``manage_users`` to add and change its users, and ``manage_accounts`` to change the settings of the accounts
      under theirs. ``django_admin`` is to open the Django admin site, and ``everything`` to read and change
      everything.
    - ``state``: ``granted``, ``denied``, or ``blocked`` for something that the user could do if they weren't
      inactive.
    - ``reason``: for a permission that is granted, what grants it: ``member``, ``superuser``, ``staff`` or
      ``account_admin``. For one that is blocked, ``inactive``. For one that is denied, the setting that the user
      would need, ``needs_admin``, ``needs_staff`` or ``needs_superuser``, or ``none`` if there is nothing to which it
      could apply.
    - ``scope``: the accounts to which it applies.
    """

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
    """
    One of a user's accounts, in the permissions diagram, and whether the user manages all of its resources.

    A ``UserPermissionMap`` has one for each account to which the user belongs and that the signed-in user
    administers.

    **Fields**

    - ``accountNumber`` and ``name``: the account's number and company name.
    - ``isShown``: whether it is the account whose settings are in the form. The values that the user hasn't saved yet
      apply to this one only.
    - ``isActive``: whether the account is active.
    - ``administers``: what lets the user manage every resource in the account: ``superuser``, ``staff`` or
      ``account_admin``. It is ``no`` if they manage only their own resources.
    - ``isTest``: whether the user is a test user in this account.
    """

    account_number: str = Field(..., description="The account number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The company name.")
    is_shown: bool = Field(..., description="Whether it is the account whose settings the form has.")
    is_active: bool = Field(..., description="Whether the account is active.")
    administers: Literal["superuser", "staff", "account_admin", "no"] = Field(
        ..., description="Whether the user manages every resource in it, and why: their role, or Account admin."
    )
    is_test: bool = Field(..., description="Whether the user is a test user in it.")


class UserPermissionMap(ConsoleSessionModel):
    """
    What a user may do with some permission settings: the response of ``GET /api/web/account/user-permission-map/``.

    The Users page draws it as a diagram, and requests it again whenever the form's role, Active, Account admin or
    Test user changes. The settings don't need to be saved, and the request saves nothing. A setting that the
    signed-in user couldn't save is refused.

    **Fields**

    - ``accounts``: the user's accounts that the signed-in user administers, by name.
    - ``hiddenAccounts``: how many other accounts the user belongs to.
    - ``permissions``: what the user may and may not do, one of each kind. They take the hidden accounts into account.
    """

    accounts: list[PermissionAccount] = Field(
        ..., description="The accounts that the user belongs to, of those that the signed-in user administers, by name."
    )
    hidden_accounts: int = Field(..., description="How many other accounts the user belongs to.")
    permissions: list[UserPermission] = Field(..., description="What the user may and may not do, one of each kind.")


class ExistingUser(ConsoleSessionModel):
    """
    The values of a user that the Users page can show and change.

    The page receives them in a ``UserDetail``, and sends them all back in a ``SaveUserRequest``. Only those that
    differ are saved. Most belong to the user as a whole. ``language``, ``isAccountAdmin`` and ``isTest`` are
    different in each of the user's accounts: the request or response says which account they are for.

    **Fields**

    - ``username``: the name with which the user is identified. It can't be changed.
    - ``password``: a new password, or empty to keep the current one. It is always empty in a response.
    - ``role``: ``user`` for an ordinary user, ``staff`` for one who manages the users and resources of the accounts
      to which they belong, or ``superuser`` for one who manages everything.
    - ``isActive``: whether the user can sign in.
    - ``language``: the language in which the account's emails to them are written, as a code such as ``en``.
    - ``isAccountAdmin``: whether the user manages all of the account's resources.
    - ``isTest``: whether the user exists only for tests. They get no emails, and the platform's unit tests delete
      them.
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
        Return the user without spaces around the values.

        :returns: The user. The password is unchanged, because a space may be part of it.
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
    """
    An account to which a user belongs, in the list of their accounts on the Users page.

    A user can belong to several accounts, as an instructor does who teaches two class sections.

    It is one of the ``accounts`` of a ``UserDetail``. The page lets the signed-in user open the settings that the
    user has in each account, or remove the user from it. ``isActive`` is about the account and not the user: the
    Providers of an inactive account answer no prompts.
    """

    account_number: str = Field(..., description="The account number, e.g. 1234-5678-9012.")
    name: str = Field(..., description="The company name.")
    is_active: bool = Field(
        ..., description="Whether the account is active. An inactive one's Providers answer no prompts."
    )


class UserDetail(ConsoleSessionModel):
    """
    A user, and what the signed-in user may change of them: the response of ``/api/web/account/user-editor/``.

    The Users page requests it with ``GET`` to show a user, and receives it again from the ``POST`` that saves one,
    and from ``POST /api/web/account/user-accounts/``. A staff user can see a user whom they may not change.

    **Fields**

    - ``user``: the user's values.
    - ``account``: the account whose ``language``, ``isAccountAdmin`` and ``isTest`` are in ``user``. It is null if
      the user is in no account that the signed-in user administers.
    - ``accounts``: the user's accounts that the signed-in user administers, by name. The user may belong to others,
      which aren't mentioned.
    - ``canAddAccounts`` and ``canRemoveAccounts``: whether the signed-in user may add the user to another account, or
      remove them from one. A user is never removed from their only account.
    - ``lockedFields``: the camelCase names of the values that the signed-in user may not change. The server refuses a
      request that changes one of them.
    - ``isSelf``: whether it is the signed-in user themselves.
    - ``canMakeSuperuser``: whether the signed-in user may choose the superuser role. Only a superuser may.
    """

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
    """
    The changes to a user: the body of ``POST /api/web/account/user-editor/``.

    The Users page sends every value of the form, and Smarter saves those that differ from the current ones. The
    response is the ``UserDetail`` after the change. If one value is refused, nothing is saved.

    **Fields**

    - ``id``: the user's id, from a ``UserDetail`` or a ``FoundUser``.
    - ``accountNumber``: the account for which the user's ``language``, ``isAccountAdmin`` and ``isTest`` are saved.
      If it is empty, those three can't change.
    - ``user``: the user's values.
    """

    id: int = Field(..., description="The user's id.")
    account_number: str = Field(
        ..., description="The number of the account that the last three values are about, or empty for none."
    )
    user: ExistingUser = Field(..., description="The user's values. Those that didn't change are left alone.")


class OwnedResourceCount(ConsoleSessionModel):
    """
    How many resources of one kind a user owns in an account, which are deleted if they are removed from it.

    Resources are what users create on Smarter, such as LLMClients, Plugins and Secrets. They belong to the user's
    membership of one account, so they can't outlast it.

    The ``owned`` list of a ``LeavingAccount`` has one for each kind of which the user owns any. ``name`` is the
    kind's plural name, e.g. ``Secrets``, for the web console to show.
    """

    name: str = Field(..., description="The kind's plural name, e.g. Secrets.")
    count: int = Field(..., description="How many.")


class LeavingAccount(ConsoleSessionModel):
    """
    What removing a user from an account would do: the response of ``GET /api/web/account/user-accounts/``.

    The Users page requests it before it asks for confirmation. The request changes nothing.

    **Fields**

    - ``refusal``: why the user can't be removed, in the language of the session. For example, someone else's
      resources may use one of theirs. It is empty if they can be removed.
    - ``owned``: the resources that the user owns in the account, by kind. They would be deleted, so if there are any,
      the ``ChangeUserAccountRequest`` that removes the user must have ``deleteOwned``.
    """

    refusal: str = Field(
        ..., description="Why the user can't be removed from the account, in the session's language, or empty."
    )
    owned: list[OwnedResourceCount] = Field(
        ..., description="What the user owns in the account, which is deleted with their place in it."
    )


class ChangeUserAccountRequest(ConsoleSessionModel):
    """
    A user to add to an account, or to remove from one: the body of ``POST /api/web/account/user-accounts/``.

    The Users page sends it, and receives the ``UserDetail`` after the change. A user who is added is sent the
    account's welcome email. Removing a user deletes what they own in the account, which can't be undone.

    **Fields**

    - ``id``: the user's id.
    - ``accountNumber``: the account that they join or leave.
    - ``action``: ``add`` or ``remove``.
    - ``deleteOwned``: confirms that the resources that the user owns in the account may be deleted. If it is false
      and there are any, the removal is refused.
    - ``shownAccountNumber``: the account whose settings the response should have, or empty. It is the one that the
      page shows, which can be another than the one that changes.
    """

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
    """
    What was typed in the search field of the Users page: the body of ``POST /api/web/account/find-users/``.

    ``text`` is one or more words, e.g. ``ada love``. A user matches if every word is part of their name, username or
    email address, in upper or lower case. The response is a ``FoundUsers``.

    It is a ``POST`` although it changes nothing, so that names and email addresses stay out of URLs, which servers
    log.
    """

    text: str = Field(..., description="Part of a name, a username or an email address, or several, e.g. ada love.")


class FoundUser(ConsoleSessionModel):
    """
    A user that the Users page suggests while the signed-in user types.

    A ``FoundUsers`` response has them. ``id`` identifies the user in the requests that follow, such as
    ``GET /api/web/account/user-editor/?user=<id>``. The other fields let the signed-in user recognize them. ``email``
    and ``name`` are empty for a user who has none.
    """

    id: int = Field(..., description="The user's id.")
    username: str = Field(..., description="The username.")
    email: str = Field(..., description="The email address, or empty.")
    name: str = Field(..., description="The first and last name, or empty.")


class FoundUsers(ConsoleSessionModel):
    """
    The users who match a search: the response of ``POST /api/web/account/find-users/``.

    It has at most 20 ``users``, by first and last name. If there are more, the signed-in user narrows the search by
    typing more. A superuser finds everyone, and a staff user the users of the accounts to which they belong, and
    themselves.
    """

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
"""The request bodies that the web console sends.

They are included in the console's schema.
"""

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
"""The responses that the views send, besides the console's session.

They are included in the console's schema too.
"""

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
