"""
The Account model, and helpers that check and unwrap a request's user.

Everything in Smarter belongs to an account. An account is a generic container for a set of users: a company, a
functional area within a company, a class section, or any other organizational unit. Users are associated with it
through their :class:`~smarter.apps.core.account.models.UserProfile`, and permissions, billing and reports are
organized by account.

**What it provides**

- :class:`Account`, with its account number, its details, and its place in the account tree (ADR-036).
- :func:`get_resolved_user`, which returns the real user behind a request's lazy ``request.user``, and
  :func:`is_authenticated_user`, which tells whether a user has signed in.
- :data:`ResolvedUserType`, the type annotation of the user that ``get_resolved_user()`` returns.
- :func:`welcome_email_context`, the values that the templates of the platform's emails to users share.

**How it works**

Creating an account needs only a name and a company name::

    account = Account.objects.create(name="acme_corp", company_name="Acme Corp")
    account.account_number  # e.g. "1234-5678-9012"

:meth:`Account.save` replaces the placeholder account number with a random one, and checks the account's place in the
tree. :meth:`Account.get_cached_object` then finds the account by its number without a query.
"""

import os
import random
from typing import TYPE_CHECKING, Optional, Union

from cache_results import cache_results
from django.contrib.auth.models import AbstractUser, AnonymousUser, User
from django.core.validators import RegexValidator
from django.db import models
from django.test.client import RequestFactory
from django.utils.functional import SimpleLazyObject

from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import SmarterDictType, required

if TYPE_CHECKING:
    from django.contrib.auth.models import _AnyUser

HERE = os.path.abspath(os.path.dirname(__file__))
ResolvedUserType = Optional[Union[User, AbstractUser, AnonymousUser]]


# pylint: disable=W0613
def should_log_verbose(level) -> bool:
    """
    Return whether the verbose logger logs, which ``smarter_settings.verbose_logging`` decides.

    :param level: The level of the log message. It is ignored.
    :returns: True if verbose logging is on.
    """
    return smarter_settings.verbose_logging


logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING])
verbose_logger = logging.getSmarterLogger(
    __name__,
    any_switches=[waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING],
    condition_func=should_log_verbose,
)


def welcome_email_context(
    first_name: str, password_emailed: Optional[bool] = None, api_key_emailed: bool = False
) -> SmarterDictType:
    """
    Return the values that the welcome email's template reads.

    They are the platform's branding, the recipient's first name, the platform's address, and which other emails the
    recipient should expect. The Slack invitation, data export and API key emails use them too. The welcome email's
    template is ``account/email/welcome.html``.

    :param first_name: The recipient's first name, or an empty string. It is capitalized.
    :param password_emailed: Whether the recipient is emailed their password separately, which the email then says.
        Defaults to the ``enable_new_user_password_email`` switch.
    :param api_key_emailed: Whether the recipient is a student who is emailed an API key separately, which the email
        then says.
    :returns: The template's context.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.platform.context_processors import branding

    first_name = first_name.capitalize()
    request = RequestFactory().get("/", HTTP_HOST=smarter_settings.environment_platform_domain)
    retval = branding(request=request)
    retval["first_name"] = first_name
    retval["environment_platform_domain"] = smarter_settings.environment_url.rstrip("/")
    if password_emailed is None:
        password_emailed = waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_NEW_USER_PASSWORD_EMAIL)
    retval["send_password_email"] = password_emailed
    retval["send_api_key_email"] = api_key_emailed
    return retval


def is_authenticated_user(user: object) -> bool:
    """
    Return whether a user has signed in.

    It reads the object's ``is_authenticated`` attribute, so it accepts a User, an AnonymousUser and the lazy
    ``request.user``. An object without the attribute, such as None, has not signed in.

    :param user: The user to check.
    :returns: True if the user has signed in.
    """
    verbose_logger.debug(
        "called for user type: %s",
        type(user),
    )
    if hasattr(user, "is_authenticated"):
        return bool(user.is_authenticated)  # type: ignore
    return False


def get_resolved_user(
    user: Union[User, AbstractUser, AnonymousUser, SimpleLazyObject, "_AnyUser"],
) -> ResolvedUserType:
    """
    Return the user object behind a request's user.

    ``request.user`` is a ``SimpleLazyObject``, which loads the user when it is first read. Code that needs a real User,
    for a type annotation or a query, calls this function to unwrap it. Any other user is returned unchanged.

    **Example**::

        resolved_user = get_resolved_user(request.user)
        if resolved_user and resolved_user.is_authenticated:
            print(resolved_user.pk)

    :param user: The user: a User, an AnonymousUser, a ``SimpleLazyObject``, a test's ``Mock`` or ``MagicMock``, or
        None.
    :returns: The user, or None if there is none.
    :raises SmarterConfigurationError: If ``user`` is an object of any other type.
    """
    verbose_logger.debug("called for user type: %s", type(user))
    if user is None:
        return None

    # this is the expected case
    if isinstance(user, (User, AnonymousUser, AbstractUser)):
        verbose_logger.debug(
            "user[%s] %s is instance of expected type: %s",
            id(user),
            user,
            type(user),
        )
        return user

    # these are manageable edge cases
    # --------------------------------

    # pylint: disable=W0212
    if isinstance(user, SimpleLazyObject):
        verbose_logger.debug(
            "user[%s] %s is instance of SimpleLazyObject, returning wrapped user: %s",
            id(user),
            user,
            type(user._wrapped),
        )
        return user._wrapped
    # Allow unittest.mock.MagicMock or Mock for testing
    if hasattr(user, "__class__") and user.__class__.__name__ in ("MagicMock", "Mock"):
        verbose_logger.debug(
            "user[%s] %s is instance of test mock: %s",
            id(user),
            user,
            type(user),
        )
        return user  # type: ignore[return-value]
    raise SmarterConfigurationError(
        f"Unexpected user type: {type(user)}. Expected Django User, AnonymousUser, SimpleLazyObject, or a test mock."
    )


class Account(MetaDataModel):
    """
    A generic container for a set of users who belong together, whatever that group is in the real world.

    Smarter attaches no meaning of its own to an account. Whoever sets up the platform decides what each account
    stands for. In practice, an account might be:

    - a company, or any other organization, with all of its employees;
    - a functional area within a company, such as Human Resources, Finance or IT;
    - a class section, e.g. the students and the instructor of Biology 101, Section 2;
    - any other organizational unit: a project team, a research lab, a branch office or a client of a consultancy.

    The fields that are named for a company, such as ``company_name``, hold the name of whatever the account stands
    for: "Acme Corp", "Acme Human Resources" or "Biology 101, Section 2".

    **Users belong to an account through a UserProfile**

    An account does not hold its users directly. Each :class:`~smarter.apps.core.account.models.UserProfile`
    associates one Django ``User`` with one account, so a user who belongs to several groups has a UserProfile in
    each. For example, an instructor who teaches two class sections is one User, with one UserProfile in each
    section's account.

    The resources that users create, such as LLMClients, Plugins and Secrets, belong to a UserProfile, and not to the
    User or to the account. An account's resources are therefore those of its UserProfiles, and what the instructor
    creates for one section stays separate from the other. Permissions, budgets and usage reports are organized by
    account for the same reason.

    An operator creates accounts with ``manage.py create_account`` or the Django admin, and an administrator creates
    them on the web console's Add New Account page.

    **Identity**

    - ``account_number``: twelve digits, e.g. ``1234-5678-9012``. :meth:`save` generates it, and it never changes.
    - ``company_name``, ``phone_number`` and the address fields: contact details. Logs leave them out or mask them.
    - ``country``, ``language``, ``timezone`` and ``currency``: ISO 3166, BCP 47, IANA and ISO 4217 codes.
    - ``is_default_account``: marks the account that a new user joins when nothing else chooses one. Only one account
      may have it.
    - ``is_active``: when it is False, the account's Providers refuse prompts.
    - ``has_students``: marks a course, whose users are students. ``manage.py create_user`` emails each student an API
      key, and a student never has more than one active key.

    **The account tree** (ADR-036)

    - ``parent``: the account above this one, e.g. a university above its departments. Null means directly under the
      Smarter account, which is the root of the tree. An account that has children can't be deleted.
    - ``share_scope``: this account, or one of its ancestors. Every account under it may read this account's shared
      resources. Null means that the account shares nothing. The Smarter account always shares with every account.
    - ``use_shared_resources``: when it is False, this account and every account under it can't use what accounts
      outside this part of the tree share. The Smarter account's resources stay available.

    See :mod:`smarter.apps.core.account.hierarchy.sharing` for how the tree decides what an account may read.

    **Example**::

        university = Account.objects.create(name="example_university", company_name="Example University")
        course = Account.objects.create(name="biology_101", company_name="Biology 101", parent=university)

    Save accounts with :meth:`save`, not with a queryset's ``update()``, which skips the checks and leaves old copies in
    the cache. Read one with :meth:`get_cached_object`.
    """

    account_number_format = RegexValidator(
        regex=SmarterValidator.VALID_ACCOUNT_NUMBER_PATTERN,
        message="Account number must be entered in the format: '9999-9999-9999'.",
    )

    account_number = models.CharField(
        validators=[account_number_format], max_length=255, unique=True, default="9999-9999-9999", blank=True, null=True
    )
    is_default_account = models.BooleanField(
        default=False,
        help_text="Indicates if this is the default account for the organization. Only one account should be marked as default.",
    )
    company_name = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=50, blank=True, null=True)
    address1 = models.CharField(max_length=255, blank=True, null=True)
    address2 = models.CharField(max_length=255, blank=True, null=True)
    city = models.CharField(max_length=255, blank=True, null=True)
    state = models.CharField(max_length=255, blank=True, null=True)
    postal_code = models.CharField(max_length=20, blank=True, null=True)
    country = models.CharField(max_length=255, default="USA", blank=True, null=True, help_text="ISO 3166 country code.")
    language = models.CharField(
        max_length=255, default="EN", blank=True, null=True, help_text="BCP 47 language tag, e.g., 'en-US'."
    )
    timezone = models.CharField(
        max_length=255, blank=True, null=True, help_text=" IANA timezone name, e.g., 'America/New_York'."
    )
    currency = models.CharField(
        max_length=255, default="USD", blank=True, null=True, help_text="ISO 4217 currency code."
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Indicates whether the account is active. Inactive accounts cannot be used for billing or resource management, nor hosting Provider apis.",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="children",
        help_text="The account above this one in its organization. Null means directly under the Smarter account, the root of the tree.",
    )
    share_scope = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="shared_with_subtrees",
        help_text="This account or one of its ancestors, whose whole subtree may read this account's resources. Null means that the account shares nothing.",
    )
    use_shared_resources = models.BooleanField(
        default=True,
        help_text="Whether this account, and every account under it, may use what accounts outside its own subtree share. The Smarter account's resources are always shared.",
    )
    has_students = models.BooleanField(
        default=False,
        help_text="Whether the account is a course's, whose users are students. create_user emails each of them an API key, and none of them has more than one active key.",
    )

    @classmethod
    def randomized_account_number(cls):
        """
        Return a random account number that no account has, e.g. ``1234-5678-9012``.

        It is three groups of four digits. The method draws again as long as the number is taken.

        :returns: The account number.
        """
        ACCOUNT_NUMBER_SEGMENTS = 3
        ACCOUNT_NUMBER_SEGMENT_LENGTH = 4

        def account_number_generator():
            """
            Return a random account number, which an account may already have.

            :returns: The number, e.g. ``1234-5678-9012``.
            """
            parts = [
                str(random.randint(0, 9999)).zfill(ACCOUNT_NUMBER_SEGMENT_LENGTH)
                for _ in range(ACCOUNT_NUMBER_SEGMENTS)
            ]
            retval = "-".join(parts)
            return retval

        account_number = account_number_generator()
        while cls.objects.filter(account_number=account_number).exists():
            account_number = account_number_generator()

        return account_number

    def save(self, *args, **kwargs):
        """
        Save the account, after checking its account number and its place in the account tree.

        A new account's placeholder number, ``9999-9999-9999``, is replaced with a random one.

        **Side effects**

        - The cached copies of the account are replaced.
        - The root of the tree is made to share with every account, if it shares with none.
        - Every account's cached list of readable accounts is cleared, if the tree or its sharing changed.
        - A warning is logged when no account is the default one.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        :raises SmarterValueError: If the account number is invalid, or was changed; or if ``parent``, ``share_scope``
            or ``use_shared_resources`` is invalid (see :meth:`validate_hierarchy`).
        :raises SmarterConfigurationError: If more than one account is already marked as the default one.
        """
        orig = None
        if self.pk is not None:
            # check if account_number is being changed on updated, if so raise error.
            orig = Account.objects.get(pk=self.pk)
            if orig.account_number != self.account_number:
                raise SmarterValueError("Account number is immutable and cannot be changed once set.")
        try:
            Account.objects.get(is_default_account=True)
        except Account.DoesNotExist:
            if orig and orig.is_default_account:
                logger.warning(
                    "this save operation will leave the platform with no default account. You should ensure that exactly one account is marked as default.",
                )
            else:
                logger.warning(
                    "No default account found when saving Account instance. Ensure that one account is marked as default.",
                )

        except Account.MultipleObjectsReturned as e:
            accounts = Account.objects.filter(is_default_account=True)
            logger.error(
                "Multiple accounts marked as default: %s. Account IDs: %s. Ensure that only one account is marked as default.",
                accounts,
                [*accounts],
            )
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.save() Multiple accounts are marked as default: {[*accounts]}. Only one default account is allowed. {e}"
            ) from e
        if self.account_number == "9999-9999-9999":
            self.account_number = self.randomized_account_number()

        SmarterValidator.validate_account_number(required(self.account_number, "account_number"))
        self.validate_hierarchy()
        super().save(*args, **kwargs)
        # UserProfile.cached_account reads accounts by pk, so a change must reach the cache.
        Account.get_cached_object(invalidate=True, pk=self.pk)
        Account.get_cached_object(invalidate=True, account_number=self.account_number)

        if self.is_root and self.share_scope_id is None:  # type: ignore[attr-defined]
            # the root shares with every account. It can only name itself once it has a pk.
            # Assigned through the relation, which sets share_scope_id: pylint can't see the
            # attribute Django derives from the ForeignKey, and reports E0203 for an assignment to it.
            self.share_scope = self
            Account.objects.filter(pk=self.pk).update(share_scope_id=self.pk)

        if self.hierarchy_changed(orig):
            self.invalidate_hierarchy()

    def delete(self, *args, **kwargs):
        """
        Delete the account, and everything that belongs to it.

        If the account shared its resources, every account's cached list of readable accounts is cleared.

        :param args: Passed to Django's ``delete()``.
        :param kwargs: Passed to Django's ``delete()``.
        :returns: Django's ``(count, counts by model)``.
        :raises ~django.db.models.ProtectedError: If the account has children. Move or delete them first.
        """
        shared = self.share_scope_id is not None  # type: ignore[attr-defined]
        retval = super().delete(*args, **kwargs)
        if shared:
            self.invalidate_hierarchy()
        return retval

    @property
    def is_root(self) -> bool:
        """
        Return whether this is the Smarter account, which is the root of the account tree.

        :returns: True for the Smarter account.
        """
        return self.account_number == SMARTER_ACCOUNT_NUMBER

    def hierarchy_changed(self, orig: Optional["Account"]) -> bool:
        """
        Return whether a save changes the account tree, or who may read this account's resources.

        A new account changes them only if it has a ``parent`` or a ``share_scope``. Its ``use_shared_resources``
        changes nothing, because no list of readable accounts exists for it yet.

        :param orig: The account as it was in the database before the save, or None for a new account.
        :returns: True if ``parent``, ``share_scope`` or ``use_shared_resources`` changed.
        """
        if orig is None:
            has_parent = self.parent_id is not None  # type: ignore[attr-defined]
            has_share_scope = self.share_scope_id is not None  # type: ignore[attr-defined]
            return has_parent or has_share_scope
        parent_changed = orig.parent_id != self.parent_id  # type: ignore[attr-defined]
        share_scope_changed = orig.share_scope_id != self.share_scope_id  # type: ignore[attr-defined]
        use_changed = orig.use_shared_resources != self.use_shared_resources
        return parent_changed or share_scope_changed or use_changed

    def invalidate_hierarchy(self) -> None:
        """Clear every account's cached list of readable accounts, after a change to the tree or to sharing."""
        # pylint: disable=C0415
        from smarter.apps.core.account.hierarchy.sharing import (
            invalidate_readable_account_ids,
        )

        logger.debug("account %s changed the account tree.", self)
        invalidate_readable_account_ids()

    def validate_root(self) -> None:
        """
        Check that the Smarter account has no parent, and uses shared resources.

        Every account is under the Smarter account, so neither setting would mean anything for it. The method does
        nothing for any other account.

        :raises SmarterValueError: If the Smarter account has a parent, or refuses shared resources.
        """
        if not self.is_root:
            return
        if self.parent_id is not None:  # type: ignore[attr-defined]
            raise SmarterValueError("The Smarter account is the root of the account tree, and can't have a parent.")
        if not self.use_shared_resources:
            raise SmarterValueError("Every account is under the Smarter account, so it can't refuse shared resources.")

    def validate_hierarchy(self) -> None:
        """
        Check ``parent``, ``share_scope`` and ``use_shared_resources`` before a save.

        - The Smarter account passes :meth:`validate_root`.
        - An account isn't its own ancestor.
        - ``share_scope`` is this account or one of its ancestors.

        :raises SmarterValueError: If one of them is invalid.
        """
        # pylint: disable=C0415
        from smarter.apps.core.account.hierarchy.sharing import ancestor_ids

        parent_id = self.parent_id  # type: ignore[attr-defined]
        share_scope_id = self.share_scope_id  # type: ignore[attr-defined]

        self.validate_root()

        ancestors: list[int] = []
        if parent_id is not None:
            try:
                ancestors = ancestor_ids(parent_id)
            except ValueError as e:
                raise SmarterValueError(f"Account {self.account_number}: {e}") from e
            if self.pk is not None and self.pk in ancestors:
                raise SmarterValueError(f"Account {self.account_number} can't be its own ancestor.")
        else:
            # pylint: disable=C0415
            from smarter.apps.core.account.hierarchy.sharing import root_account_id

            root_id = root_account_id()
            if root_id is not None and not self.is_root:
                ancestors = [root_id]

        if share_scope_id is None:
            return
        if self.pk is not None and share_scope_id == self.pk:
            return
        if share_scope_id not in ancestors:
            raise SmarterValueError(
                f"Account {self.account_number} may share its resources only with itself or one of its ancestors."
            )

    @classmethod
    def get_by_account_number(cls, account_number):
        """
        Return the account that has an account number, or None.

        It always queries the database.

        :param account_number: The account number, e.g. ``1234-5678-9012``.
        :returns: The account, or None if there is none.
        """
        try:
            return cls.objects.get(account_number=account_number)
        except cls.DoesNotExist:
            return None

    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        account_number: Optional[str] = None,
        company_name: Optional[str] = None,
        **kwargs,
    ) -> "Account":
        """
        Return an account from the cache, or from the database if it isn't cached.

        Give one argument to look it up by. If there are several, the first of ``account_number``, ``company_name``,
        ``name`` and ``pk`` is used.

        **Example**::

            account = Account.get_cached_object(account_number="1234-5678-9012")

        :param args: Passed to the base class's method.
        :param invalidate: Whether to clear the cached copy first, so that the account is read from the database.
        :param pk: The account's primary key.
        :param name: The account's name, e.g. ``acme_corp``.
        :param account_number: The account number.
        :param company_name: The company name, which must match exactly.
        :param kwargs: Passed to the base class's method.
        :returns: The account. It is never None.
        :raises Account.DoesNotExist: If no account matches.
        :raises Account.MultipleObjectsReturned: If several accounts have the name or the company name.
        """
        logger.debug(
            "called with pk=%s, name=%s, account_number=%s, company_name=%s, invalidate=%s",
            pk,
            name,
            account_number,
            company_name,
            invalidate,
        )

        @cache_results(cls.cache_expiration)
        def _get_account_by_number(account_number: Optional[str], class_name: str) -> "Account":
            """
            Read an account from the database.

            The result is cached.

            :param account_number: The account's number.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The account.
            :raises Account.DoesNotExist: If there is no such account, which isn't cached.
            """
            try:
                logger.debug("cache miss for account_number=%s", account_number)
                return cls.objects.get(account_number=account_number)
            except cls.DoesNotExist as e:
                logger.debug("no Account found for account_number=%s", account_number)
                raise cls.DoesNotExist(f"No Account found with account_number={account_number}") from e

        @cache_results(cls.cache_expiration)
        def _get_account_by_company_name(company_name: Optional[str], class_name: str) -> "Account":
            """
            Read an account from the database.

            The result is cached.

            :param company_name: The company's name.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The account.
            :raises Account.DoesNotExist: If there is no such account, which isn't cached.
            """
            try:
                logger.debug("cache miss for company_name=%s", company_name)
                return cls.objects.get(company_name=company_name)
            except cls.DoesNotExist as e:
                logger.debug(
                    "no Account found for company_name=%s",
                    company_name,
                )
                raise cls.DoesNotExist(f"No Account found with company_name={company_name}") from e

        # an argument that wasn't given is None: its lookup never cached anything, so there is nothing to invalidate.
        if invalidate:
            _get_account_by_number.invalidate(account_number=account_number, class_name=Account.__name__)
            _get_account_by_company_name.invalidate(company_name=company_name, class_name=Account.__name__)

        retval: "Account"
        if account_number:
            retval = _get_account_by_number(account_number=account_number, class_name=Account.__name__)
            return retval

        if company_name:
            retval = _get_account_by_company_name(company_name=company_name, class_name=Account.__name__)
            return retval

        return super().get_cached_object(*args, invalidate=invalidate, pk=pk, name=name, **kwargs)  # type: ignore[return-value]

    # pylint: disable=missing-class-docstring
    class Meta:
        verbose_name = "Account"
        verbose_name_plural = "Accounts"

    def masked_company_name(self) -> str:
        """
        Return the company name with all but its last four characters masked, for logs, e.g. ``****Corp``.

        A company name is often a person's name, so it isn't logged as it is.
        :meth:`UserProfile.__str__ <smarter.apps.core.account.models.UserProfile.__str__>` masks it in the same way.

        :returns: The masked company name, or an empty string if there is none.
        """
        company_name = self.company_name or ""
        return self.mask_string(company_name)

    def __str__(self) -> str:
        """
        The account's string form, e.g. ``3141-5926-5359 - ****Corp``.

        It is written to logs, so the company name is masked (:meth:`masked_company_name`). The account
        number identifies the account; the admin's columns show the company name itself.
        """
        return str(self.account_number) + " - " + self.masked_company_name()

    def __repr__(self) -> str:
        """The account's developer form, with its pk and account number, and its company name masked."""
        return f"<{self.__class__.__name__} pk={self.pk} account_number={self.account_number} company_name={self.masked_company_name()}>"


__all__ = [
    "Account",
    "is_authenticated_user",
    "get_resolved_user",
    "ResolvedUserType",
]
