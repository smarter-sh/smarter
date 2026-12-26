# pylint: disable=W0613
"""
The UserProfile model: a person's membership of an account, and their settings there.

Django's ``User`` is a person who can sign in, and an :class:`~smarter.apps.core.account.models.Account` is a container
for users who belong together: a company, a department, a class section, or any other organizational unit. A UserProfile
joins the two, and most of the platform works with it rather than with either of them:
resources, permissions, budgets and charges all refer to one.

**What it provides**

- :class:`UserProfile`: one person in one account.
- :func:`user_administers_account`: whether a user manages every resource of an account.
- :func:`active_language`: the language of the current request, which a new profile stores.
- :class:`SmarterBaseModelManager` and :class:`SmarterBaseQuerySetWithPermissions`: the ``objects`` of UserProfile, and
  the base classes of the ones that owned resources have
  (:mod:`~smarter.apps.core.account.models.metadata_with_ownership`).

**How it works**

Jane signs up, and a UserProfile is created for her in the default account. Later, a university adds her to its own
account, so she has two. The web console's user menu lets her choose the profile to work as.
:meth:`UserProfile.get_cached_object`, called with only her user, returns that profile for the rest of the request, and
her newest profile when she hasn't chosen one.
"""

import os
import uuid
from typing import Any, Optional, Sequence, TypeVar, overload
from urllib.parse import urljoin

from cache_results import cache_results

# django stuff
from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.db.models import Manager, QuerySet
from django.db.models.expressions import Combinable
from django.db.models.query import Prefetch
from django.templatetags.static import static
from django.utils import translation

# our stuff
from smarter.apps.core.account.session.profile_selection import selected_user_profile_id
from smarter.apps.core.account.signals import new_user_created
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .account import Account
from .account_contact import AccountContact

HERE = os.path.abspath(os.path.dirname(__file__))

_GenericTypeVar = TypeVar("_GenericTypeVar", bound="models.Model")
"""
The model that a queryset or a manager returns, for type checkers.

It can be any Django model.

See `django-stubs <https://github.com/typeddjango/django-stubs>`_ on custom querysets.
"""


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

DEFAULT_PROFILE_IMAGE = "images/avatars/default-profile.svg"
"""The static image of a user who has neither uploaded one nor signed in with a service that supplies one."""


def profile_image_upload_to(instance: "UserProfile", filename: str) -> str:
    """
    Return the storage path of an uploaded profile image.

    The file is renamed to a random uuid, and keeps only its extension. The image's public url therefore reveals nothing
    about the user or the original file, and a new image is never confused with an older one in a cache.

    :param instance: The UserProfile that the image belongs to.
    :param filename: The name of the uploaded file.
    :returns: The path within the default storage, e.g. ``account/profile_images/<uuid>.png``.
    """
    extension = os.path.splitext(filename)[1].lower()
    return f"account/profile_images/{uuid.uuid4().hex}{extension}"


class SmarterBaseQuerySetWithPermissions(QuerySet[_GenericTypeVar]):
    """
    A list of rows that only the platform's own operators may see or manage as a whole.

    It is the strictest form of Smarter's permission queries: a superuser gets every row, and anyone else gets none.
    That suits rows without an owner to compare the user with, such as UserProfiles: a member may not browse the
    platform's users.

    A resource that belongs to someone needs finer rules, which
    :class:`~smarter.apps.core.account.models.SmarterQuerySetWithPermissions` adds by overriding both methods. Rows of
    this class can still be reached with ``filter()`` and ``get()``, which check no permissions.

    See `Creating a manager with QuerySet methods
    <https://docs.djangoproject.com/en/6.0/topics/db/managers/#creating-a-manager-with-queryset-methods>`_ in Django's
    documentation, and `django-stubs <https://github.com/typeddjango/django-stubs>`_ on custom querysets.
    """

    def with_read_permission_for(self, user: User) -> "SmarterBaseQuerySetWithPermissions[_GenericTypeVar]":
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user, or an ``AnonymousUser``. None isn't accepted.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        if user.is_superuser:
            logger.debug(
                "user is superuser, returning all resources.",
            )
            return self.all()
        return self.none()

    def with_ownership_permission_for(self, user: User) -> "SmarterBaseQuerySetWithPermissions[_GenericTypeVar]":
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user. Any value that isn't a User gets no rows.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        if not isinstance(user, User):
            logger.debug(
                "user is not an instance of User: %s",
                user,
            )
            return self.none()

        if user.is_superuser:
            logger.debug(
                "user is superuser, returning all resources.",
            )
            return self.all()
        return self.none()


class SmarterBaseModelManager(Manager[_GenericTypeVar]):
    """
    The ``objects`` of UserProfile, and the base class of the managers of owned resources.

    It gives a model the permission queries of :class:`SmarterBaseQuerySetWithPermissions`.
    :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModelManager` extends it with the rules for resources
    that have an owner.

    Its other methods, such as :meth:`filter` and :meth:`order_by`, are Django's own. They are defined here only so that
    type checkers know that the result is a SmarterBaseQuerySetWithPermissions. They check no permissions.
    """

    # --------------------------------------------------------------------------
    # Override base Manager methods to return SmarterBaseQuerySetWithPermissions
    # to ensure all queries go through the permission-aware queryset.
    # --------------------------------------------------------------------------
    def get_queryset(self) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions for the model."""
        return SmarterBaseQuerySetWithPermissions(self.model, using=self._db)

    def filter(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with the applied filter."""
        return self.get_queryset().filter(*args, **kwargs)

    def exclude(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with the applied exclusion."""
        return self.get_queryset().exclude(*args, **kwargs)

    def none(self) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns an empty SmarterBaseQuerySetWithPermissions."""
        return self.get_queryset().none()

    def complex_filter(self, filter_obj) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with the applied complex filter."""
        return self.get_queryset().complex_filter(filter_obj)

    # pylint: disable=W0622
    def union(self, *other_qs, all=False) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions representing the union of querysets."""
        return self.get_queryset().union(*other_qs, all=all)

    def intersection(self, *other_qs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions representing the intersection of querysets."""
        return self.get_queryset().intersection(*other_qs)

    def difference(self, *other_qs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions representing the difference of querysets."""
        return self.get_queryset().difference(*other_qs)

    def select_for_update(
        self, nowait: bool = False, skip_locked: bool = False, of: Sequence[str] = (), no_key: bool = False
    ) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with select_for_update applied."""
        return self.get_queryset().select_for_update(nowait=nowait, skip_locked=skip_locked, of=of, no_key=no_key)

    @overload
    def select_related(self, clear: None, /) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    @overload
    def select_related(self, *fields: str) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    def select_related(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with select_related applied."""
        return self.get_queryset().select_related(*args, **kwargs)

    @overload
    def prefetch_related(self, clear: None, /) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    @overload
    def prefetch_related(self, *lookups: str | Prefetch) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    def prefetch_related(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with prefetch_related applied."""
        return self.get_queryset().prefetch_related(*args, **kwargs)

    def annotate(self, *args: Any, **kwargs: Any) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with annotate applied."""
        return self.get_queryset().annotate(*args, **kwargs)

    def alias(self, *args: Any, **kwargs: Any) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with alias applied."""
        return self.get_queryset().alias(*args, **kwargs)

    def order_by(self, *field_names: str | Combinable) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with order_by applied."""
        return self.get_queryset().order_by(*field_names)

    def distinct(self, *field_names: str) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Returns a SmarterBaseQuerySetWithPermissions with distinct applied."""
        return self.get_queryset().distinct(*field_names)

    # --------------------------------------------------------------------------
    # Custom permission-based queryset methods for filtering by user_profile
    # read and ownership permissions.
    # --------------------------------------------------------------------------
    def with_read_permission_for(self, user: User) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user, or an ``AnonymousUser``. None isn't accepted.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        return self.get_queryset().with_read_permission_for(user)

    def with_ownership_permission_for(self, user: User) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user. Any value that isn't a User gets no rows.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        return self.get_queryset().with_ownership_permission_for(user)


def active_language() -> str:
    """
    Return the active language, as a code of ``settings.LANGUAGES``.

    During a request, this is the language that Django's ``LocaleMiddleware`` chose for the web
    console: the language cookie's, or else the best match for the browser's ``Accept-Language``
    header. A console sign-up stores it as the new :attr:`UserProfile.language`. Outside a request,
    or for a language that isn't in ``settings.LANGUAGES``, it is ``settings.LANGUAGE_CODE``.

    :returns: The language code, e.g. ``en``, ``es`` or ``pt-br``.
    """
    try:
        return translation.get_supported_language_variant(translation.get_language() or settings.LANGUAGE_CODE)
    except LookupError:
        return settings.LANGUAGE_CODE


def user_administers_account(user: object, user_profile: Optional["UserProfile"]) -> bool:
    """
    Return whether a user administers an account, and so may manage the resources of its members.

    The private resources of other users are excepted, for everyone but a superuser.

    - A superuser administers every account.
    - A user with ``User.is_staff`` administers each account that they have a profile in, and no other. The same flag
      opens the Django admin site.
    - A user whose profile in the account has ``is_account_admin`` administers that account, and gains nothing else. It
      is the role of a department's administrator, in an organization of several accounts (ADR-036).

    :param user: The user, e.g. a request's. None, or an anonymous user, administers nothing.
    :param user_profile: The user's profile in the account. With None, or another user's profile, only a superuser
        administers the account.
    :returns: True if the user administers the account.
    """
    if user is None:
        return False
    # "is True", so that only a real flag counts, never e.g. a test double's automatic attribute.
    if getattr(user, "is_superuser", False) is True:
        return True
    if user_profile is None:
        return False
    user_pk = getattr(user, "pk", None)
    if user_pk is None:
        return False
    if user_profile.user_id != user_pk:  # type: ignore[attr-defined]
        return False
    if getattr(user, "is_staff", False) is True:
        return True
    retval = bool(user_profile.is_account_admin)
    return retval


class UserProfile(MetaDataModel):
    """
    One person's membership of one account: who they are there, and what they may do there.

    A Django ``User`` is a person who can sign in. An :class:`~smarter.apps.core.account.models.Account` is a group of
    people, such as a company, a department or a class section. A UserProfile puts the person in the group, as an
    employee badge or a place on a class list does. In practice, a UserProfile might be:

    - an employee's place in their company's account;
    - a student's enrollment in a class section;
    - an IT specialist's membership of each department that they support, one UserProfile per department;
    - a consultant's place in the account of one of their clients.

    **One person can have several**

    A user has exactly one UserProfile in each account that they belong to. For example, Maria teaches two sections of
    Biology 101, and studies in an evening course. She signs in as one User, and has three UserProfiles. She can be an
    administrator in both of her sections and an ordinary member of the evening course, because ``is_account_admin``
    belongs to the UserProfile. The **Change Profile** item of the web console's user menu selects the one that she is
    working as.

    **It is the owner of everything that the person creates**

    Resources belong to a UserProfile, and not to the User. The LLMClients that Maria builds for her morning section
    belong to her profile there, so they never appear in the evening course. Budgets, charges and usage reports refer
    to UserProfiles for the same reason: what Maria spends in one account is not mixed with what she spends in
    another. Deleting a UserProfile deletes the resources that it owns. See
    :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`.

    **Fields**

    - ``user`` and ``account``: the person and the group. The combination is unique. Never change either of
      them on a saved UserProfile, because its resources would move with it: create another UserProfile instead.
    - ``is_account_admin``: whether the person administers this account, and only this one. ``User.is_staff`` is
      broader: it makes the person an administrator of every account that they belong to, and opens the Django admin
      site.
    - ``language``: the language in which the person is sent emails, a code of ``settings.LANGUAGES`` such as ``es``.
      The console's sign-up stores the language of the sign-up request (see :func:`active_language`).
    - ``console_language``: the language that the person chose in the web console's menu. It is empty until they
      choose one.
    - ``profile_image`` and ``profile_image_url``: the picture that the person uploaded, and the one that their OAuth
      provider supplied at login. The uploaded one takes precedence. Read :attr:`avatar_url`.
    - ``welcomed_at`` and ``show_welcome_at_startup``: when the person first closed the web console's welcome dialog,
      and whether it opens at every sign-in. See :mod:`smarter.apps.backoffice.console.dashboard.views.welcome`.
    - ``is_test``: marks a profile that a unit test created. Its emails are only logged.

    **Creating one has side effects**

    Saving a new UserProfile also creates an :class:`~smarter.apps.core.account.models.AccountContact` for the person,
    which sends them the welcome email, and sends the ``new_user_created`` signal.

    **Example**

    .. code-block:: python

        UserProfile.objects.create(name="maria", user=maria, account=biology_101_section_1, is_account_admin=True)
        UserProfile.objects.create(name="maria", user=maria, account=evening_course)

        # the profile of a user in an account, from the cache
        UserProfile.get_cached_object(user=maria, account=evening_course)
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "account"], name="account_userprofile_unique"),
        ]

    objects: SmarterBaseModelManager = SmarterBaseModelManager()

    # Add more fields here as needed
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="user_profile",
    )
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="user_profiles")
    profile_image_url = models.URLField(
        blank=True, null=True, help_text="URL to the user's profile image, provided via oauth."
    )
    profile_image = models.ImageField(
        upload_to=profile_image_upload_to,
        blank=True,
        null=True,
        help_text="The user's own profile image, uploaded in the web console. Takes precedence over profile_image_url.",
    )
    is_test = models.BooleanField(
        default=False, help_text="Indicates if this profile is used for unit testing purposes."
    )
    is_account_admin = models.BooleanField(
        default=False,
        help_text=(
            "Whether the user administers this account, and only this one: they manage every resource in it. "
            "Unlike User.is_staff, it gives no access to the Django admin site, and no rights in the user's other accounts."
        ),
    )
    welcomed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text="When the user first closed the web console's welcome dialog. Empty until they have seen it.",
    )
    show_welcome_at_startup = models.BooleanField(
        default=False,
        help_text=(
            "Whether the web console's welcome dialog opens by itself each time the user signs in: "
            "its Show at startup box. Unticked, it opens by itself only until the user first closes it."
        ),
    )
    language = models.CharField(
        max_length=10,
        choices=settings.LANGUAGES,
        default=settings.LANGUAGE_CODE,
        help_text="The user's preferred language, in which they are sent emails, e.g. the welcome email.",
    )
    console_language = models.CharField(
        max_length=10,
        choices=settings.LANGUAGES,
        blank=True,
        default="",
        help_text=(
            "The language that the user chose in the web console's language menu, which the console restores "
            "when the browser has no language cookie, e.g. on another device. Empty until they choose one."
        ),
    )

    @property
    def administers_account(self) -> bool:
        """
        Return whether this profile's user administers its account.

        See :func:`user_administers_account`.

        :returns: True if the user may manage every resource of the account that isn't another user's private one.
        """
        retval = user_administers_account(self.user, self)
        return retval

    @property
    def avatar_url(self) -> str:
        """
        Return the url of the image that represents this user in the web console.

        It is the first of these that exists: the image that the user uploaded, the image that the oauth provider
        (Google, GitHub or LinkedIn) supplied when they signed in, and the default image.

        An uploaded image's own url is absolute with S3, and a path with ``FileSystemStorage``, which is used when AWS
        isn't configured. The path is joined to ``smarter_settings.environment_url``.

        :returns: An absolute url, or the static url of the default image.
        """
        if self.profile_image:
            url = self.profile_image.url
            if SmarterValidator.is_valid_url(url):
                return url
            return urljoin(smarter_settings.environment_url, url)
        if self.profile_image_url:
            return self.profile_image_url
        return static(DEFAULT_PROFILE_IMAGE)

    @property
    def cached_user(self) -> User:
        """
        Return the profile's user, from the cache unless it is already loaded.

        :returns: The user.
        """
        if not UserProfile.user.is_cached(self):  # type: ignore[attr-defined]
            # pylint: disable=import-outside-toplevel
            from smarter.apps.core.account.caching import get_cached_user_for_user_id

            self.user = get_cached_user_for_user_id(user_id=self.user_id)  # type: ignore[attr-defined]
        return self.user

    @property
    def cached_account(self) -> Account:
        """
        Return the profile's account, from the cache unless it is already loaded.

        :returns: The account.
        """
        if not UserProfile.account.is_cached(self):  # type: ignore[attr-defined]
            self.account = Account.get_cached_object(pk=self.account_id)  # type: ignore[attr-defined]
        return self.account

    def add_to_account_contacts(self, is_primary: bool = False):
        """
        Make the user a contact of the account, so that they receive its emails.

        :meth:`save` calls it for a new profile. A new contact is sent the welcome email, in the user's
        :attr:`language`. A user without a first or last name is entered as ``account`` or ``contact``.

        :param is_primary: Whether the user becomes the account's primary contact. False also removes the role from a
            user who has it.
        :raises SmarterValueError: If ``is_primary`` is True, and the account already has another primary contact.
        """
        contact = {
            "account": self.account,
            "email": self.user.email,
            "is_test": self.is_test,
            "first_name": self.user.first_name or "account",
            "last_name": self.user.last_name or "contact",
        }
        account_contact = AccountContact.objects.filter(**contact).first()
        if account_contact is None:
            # saving a new contact sends it the welcome email, in the user's language.
            account_contact = AccountContact(**contact)
            account_contact.save(language=self.language)
        if account_contact.is_primary != is_primary:
            account_contact.is_primary = is_primary
            account_contact.save()

    def save(self, *args, **kwargs):
        """
        Save the profile, and introduce a new user to the account.

        A new profile's user becomes a contact of the account, and is sent the welcome email. They become its primary
        contact if it has none. Then the ``new_user_created`` signal is sent.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        :raises SmarterValueError: If the user or the account is None.
        """
        logger.debug(
            "called for UserProfile with user: %s and account: %s",
            self.user,
            self.account,
        )
        is_new = self.pk is None

        if self.user is None or self.account is None:
            raise SmarterValueError("User and Account cannot be null")
        super().save(*args, **kwargs)
        if is_new:
            # ensure that at least one person is on the account contact list
            is_primary = AccountContact.objects.filter(account=self.account, is_primary=True).count() == 0
            self.add_to_account_contacts(is_primary=is_primary)
            new_user_created.send(sender=self.__class__, user_profile=self)
        else:
            orig = UserProfile.objects.get(pk=self.pk)
            if orig.account != self.account or orig.user != self.user:
                raise SmarterValueError("Cannot change the account or user of an existing UserProfile")

    @classmethod
    def admin_for_account(cls, account: Account) -> User:
        """
        Return the user who represents an account, creating one if the account has no users.

        It is the first of these that exists, the user with the lowest id if there are several:

        1. An administrator of the account, by ``is_account_admin`` or ``User.is_staff``.
        2. Any user of the account. An error is logged, because the account has no administrator.
        3. A new administrator of the account's own, from
           :func:`~smarter.apps.core.account.caching.get_cached_admin_user_for_account`. The platform's admin is never
           added to the account. The new user can't sign in until an operator sets their password.

        The answer is cached.

        :param account: The account.
        :returns: The user.
        """

        @cache_results(cls.cache_expiration)
        def _get_admin_for_account(account_id: int, class_name: str) -> Optional[User]:

            # the account's administrators: by UserProfile.is_account_admin, or by User.is_staff.
            admins = cls.objects.filter(account_id=account_id).filter(
                models.Q(is_account_admin=True) | models.Q(user__is_staff=True)
            )
            first_admin = admins.order_by("user__id").first()
            if first_admin is not None:
                return first_admin.user

            logger.error(
                "No admin found for account %s",
                account,
            )

            users = cls.objects.filter(account_id=account_id).order_by("user__id")
            first_user = users.first()
            if first_user is not None:
                return first_user.user

            logger.error(
                "No user for account %s",
                account,
            )
            # an account without members gets an administrator of its own, never the platform's admin, who would
            # otherwise belong to every such account.
            # pylint: disable=C0415
            from smarter.apps.core.account.caching import (
                get_cached_admin_user_for_account,
            )

            admin_user = get_cached_admin_user_for_account(account=account)  # type: ignore[arg-type]
            logger.warning(
                "Created an administrator for account %s.",
                account,
            )
            return admin_user

        return _get_admin_for_account(account_id=account.id, class_name=UserProfile.__name__)  # type: ignore[return-value]

    @classmethod
    def get_selected_object(cls, user_id: Optional[int]) -> Optional["UserProfile"]:
        """
        Return the profile that a user chose to work as, in the web console's user menu.

        A user with several profiles chooses one with **Change Profile**, which stores its id in the session. During a
        request, the id is in :data:`~smarter.apps.core.account.session.profile_selection.selected_user_profile_id`. See
        :mod:`smarter.apps.core.account.session.profile_selection`.

        :param user_id: The id of the user whose profile is needed.
        :returns: The chosen profile, or None if this request has no choice, the profile belongs to another user, or it
            no longer exists.
        """
        profile_id = selected_user_profile_id.get()
        if not profile_id or not user_id:
            return None
        try:
            user_profile = cls.get_cached_object(pk=profile_id)
        except cls.DoesNotExist:
            logger.debug(
                "the chosen UserProfile %s no longer exists",
                profile_id,
            )
            return None
        if user_profile.user_id != user_id:  # type: ignore[attr-defined]
            return None
        return user_profile

    @classmethod
    def _fetch_by_user_and_account(
        cls,
        user_id: Optional[int],
        account_id: Optional[int],
        user: Optional[User],
        account: Optional[Account],
    ) -> "UserProfile":
        """
        Retrieve a user's profile in an account, uncached.

        :meth:`get_cached_object` caches it.

        :param user_id: The user's id.
        :param account_id: The account's id.
        :param user: The user, for the error message.
        :param account: The account, for the error message.
        :returns: The user profile.
        :raises UserProfile.DoesNotExist: If the user has no profile in the account.
        """
        try:
            retval = (
                UserProfile.objects.prefetch_related("tags")
                .select_related("user", "account")
                .get(user_id=user_id, account_id=account_id)
            )
            logger.debug(
                "fetched %s for user_id: %s and account_id: %s",
                cls.__name__,
                user_id,
                account_id,
            )
            _ = retval.user
            _ = retval.account
            return retval
        except UserProfile.DoesNotExist as e:
            logger.debug(
                "no %s found for user_id: %s, account_id: %s",
                UserProfile.__name__,
                user_id,
                account_id,
            )
            raise UserProfile.DoesNotExist(f"No UserProfile found for user {user} and account {account}") from e

    @classmethod
    def _fetch_by_user(
        cls,
        user_id: Optional[int],
        user: Optional[User],
        account: Optional[Account],
    ) -> "UserProfile":
        """
        Retrieve a user's profile, the newest one if they have several, uncached.

        :meth:`get_cached_object` caches it.

        :param user_id: The user's id.
        :param user: The user, for the error messages.
        :param account: The account, for the error messages.
        :returns: The user profile.
        :raises UserProfile.DoesNotExist: If the user has no profile.
        """
        try:
            retval = UserProfile.objects.prefetch_related("tags").select_related("user", "account").get(user_id=user_id)
            logger.debug(
                "fetched %s for user_id: %s",
                cls.__name__,
                user_id,
            )
            _ = retval.user
            _ = retval.account
            return retval
        except UserProfile.DoesNotExist as e:
            logger.debug(
                "no %s found for user_id: %s",
                UserProfile.__name__,
                user_id,
            )
            raise UserProfile.DoesNotExist(f"No UserProfile found for user {user} and account {account}") from e
        except UserProfile.MultipleObjectsReturned as e:
            retval = (
                UserProfile.objects.prefetch_related("tags")
                .select_related("user", "account")
                .filter(user_id=user_id)
                .order_by("-pk")
                .first()
            )
            # A user has one UserProfile per account, so this is expected:
            # without an account, the newest profile is the user's default.
            logger.debug(
                "user_id %s has more than one UserProfile. Defaulting to the newest: %s",
                user_id,
                retval,
            )
            if not retval:
                raise UserProfile.DoesNotExist(
                    f"No UserProfile found for user {user} and account {account} after MultipleObjectsReturned exception."
                ) from e
            return retval

    @classmethod
    def _fetch_by_account(cls, account_id: Optional[int], account: Optional[Account]) -> Optional["UserProfile"]:
        """
        Retrieve the profile of an account's admin, uncached.

        :meth:`get_cached_object` caches it.

        :param account_id: The account's id.
        :param account: The account whose id is ``account_id``.
        :returns: The admin's profile, the account's first profile if the admin has several, or None.
        """
        admin_user = None
        try:
            # account is the instance whose id is account_id: the caller passes account.pk.
            admin_user = UserProfile.admin_for_account(account)  # type: ignore[arg-type]
            retval = (
                UserProfile.objects.prefetch_related("tags")
                .select_related("user", "account")
                .get(account_id=account_id, user=admin_user)
            )
            logger.debug(
                "fetched %s for account admin %s",
                UserProfile.__name__,
                retval,
            )
            _ = retval.user
            _ = retval.account
            return retval
        except UserProfile.DoesNotExist:
            logger.debug(
                "no %s found for account admin %s",
                UserProfile.__name__,
                admin_user,
            )
            return None
        except UserProfile.MultipleObjectsReturned:
            logger.error(
                "Multiple UserProfiles found for account_id %s. Defaulting to first result.",
                account_id,
            )
            return (
                UserProfile.objects.prefetch_related("tags")
                .select_related("user", "account")
                .filter(account_id=account_id)
                .first()
            )

    @classmethod
    def _user_by_username(cls, username: str) -> User:
        """
        Retrieve a user by username.

        :param username: The username.
        :returns: The user.
        :raises User.DoesNotExist: If there is no user with this username.
        """
        try:
            user = User.objects.get(username=username)
            logger.debug(
                "fetched user by username: %s",
                username,
            )
        except User.DoesNotExist as e:
            logger.error(
                "No user found with username %s.",
                username,
            )
            raise User.DoesNotExist(f"No user found with username {username}") from e
        return user

    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        user: Optional[User] = None,
        username: Optional[str] = None,
        account: Optional[Account] = None,
        **kwargs,
    ) -> "UserProfile":
        """
        Return one profile from the cache, or from the database if it isn't cached.

        What it returns depends on what is given:

        - ``user`` or ``username``, with an ``account``: the user's profile in that account.
        - ``user`` or ``username`` alone: the profile that the user chose in the web console for this request
          (:meth:`get_selected_object`), or else their newest.
        - ``account`` alone: the profile of the account's administrator (:meth:`admin_for_account`).
        - ``name`` or ``pk``: that profile.

        **Example**::

            UserProfile.get_cached_object(user=request.user)
            UserProfile.get_cached_object(user=user, account=account)

        :param args: Passed to the base class's method.
        :param invalidate: Whether to clear the cached copy first, so that the profile is read from the database.
        :param pk: The profile's primary key.
        :param name: The profile's name.
        :param user: The user.
        :param username: The user's username. It is ignored if ``user`` is given.
        :param account: The account.
        :param kwargs: Passed to the base class's method.
        :returns: The profile. It can be None only when ``account`` alone is given, and its administrator has no profile
            there.
        :raises UserProfile.DoesNotExist: If no profile matches.
        :raises ~django.core.exceptions.ObjectDoesNotExist: ``User.DoesNotExist``, if no user has the username.
        """

        # the cached functions take ids, not model instances: an argument is part of the cache key,
        # and a key must be built from plain values. The key is also built from the function's module
        # and qualified name, so each cached function stays defined here.
        @cache_results(cls.cache_expiration)
        def _get_object_by_user_and_account(
            user_id: Optional[int], account_id: Optional[int], class_name: str = cls.__name__
        ) -> "UserProfile":
            logger.debug(
                "called with pk: %s, name: %s, user_id: %s, username: %s, account_id: %s, invalidate: %s",
                pk,
                name,
                user_id,
                username,
                account_id,
                invalidate,
            )
            return cls._fetch_by_user_and_account(user_id, account_id, user, account)

        @cache_results(cls.cache_expiration)
        def _get_object_by_user(user_id: Optional[int], class_name: str = cls.__name__) -> "UserProfile":
            return cls._fetch_by_user(user_id, user, account)

        @cache_results(cls.cache_expiration)
        def _get_object_by_account(
            account_id: Optional[int], class_name: str = cls.__name__
        ) -> Optional["UserProfile"]:
            return cls._fetch_by_account(account_id, account)

        if username and not user:
            user = cls._user_by_username(username)

        user_id = user.pk if user else None
        account_id = account.pk if account else None

        # an argument that wasn't given is None: its lookup never cached anything, so there is nothing to invalidate.
        if invalidate:
            _get_object_by_user_and_account.invalidate(
                user_id=user_id, account_id=account_id, class_name=UserProfile.__name__
            )
            _get_object_by_user.invalidate(user_id=user_id, class_name=UserProfile.__name__)
            _get_object_by_account.invalidate(account_id=account_id, class_name=UserProfile.__name__)

        if user or account:
            # None when only an account is given, and it has no admin profile. Callers test the
            # result, although the signature says UserProfile.
            retval: Optional[UserProfile]
            if user and account:
                retval = _get_object_by_user_and_account(user_id, account_id, UserProfile.__name__)
            elif user:
                # the profile that the user chose in the user menu, else their newest one.
                retval = cls.get_selected_object(user_id) or _get_object_by_user(
                    user_id=user_id, class_name=UserProfile.__name__
                )
            else:
                retval = _get_object_by_account(account_id=account_id, class_name=UserProfile.__name__)
            return retval  # type: ignore[return-value]

        return super().get_cached_object(*args, invalidate=invalidate, pk=pk, name=name, **kwargs)  # type: ignore[return-value]

    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, user: Optional[User] = None, **kwargs
    ) -> QuerySet["UserProfile"]:
        """
        Return the profiles of a user, one per account that they belong to, from the cache if they are there.

        :param invalidate: Whether to clear the cached list first. It has no effect without a ``user``.
        :param user: The user. Without one, every profile on the platform is returned.
        :param kwargs: Ignored.
        :returns: The profiles.
        """

        @cache_results(cls.cache_expiration)
        def _get_objects_by_user(user_id: int, class_name: str = cls.__name__) -> QuerySet["UserProfile"]:
            logger.debug(
                "called with invalidate: %s,  user: %s, kwargs: %s",
                invalidate,
                user,
                kwargs,
            )
            retval = UserProfile.objects.prefetch_related("tags").select_related("user", "account").filter(user=user)
            logger.debug(
                "fetched %s objects for user_id: %s. count: %s",
                cls.__name__,
                user_id,
                len(retval),
            )
            return retval

        if isinstance(user, User):
            if invalidate:
                _get_objects_by_user.invalidate(user_id=user.id, class_name=UserProfile.__name__)  # type: ignore[call-arg]
            return _get_objects_by_user(user_id=user.id, class_name=UserProfile.__name__)  # type: ignore[return-value]

        return super().get_cached_objects()  # type: ignore[return-value]

    def __str__(self) -> str:
        """
        The profile's string form, e.g. ``pk=42 ****Corp-j****@example.com``.

        It is written to logs, so the company name and the user's email are masked with
        :meth:`~smarter.common.mixins.helper_mixin.SmarterHelperMixin.mask_string` and
        :func:`~smarter.common.utils.mask_email`.
        The pk identifies the row.
        """
        user_identifier = "NoUser"
        company_name = "NoAccount"
        try:
            if self.user and self.user.email:
                user_identifier = mask_email(self.user.email)
            elif self.user:
                user_identifier = self.user.username
            else:
                user_identifier = "NoUser"
            if self.account:
                company_name = self.mask_string(self.account.company_name or "")
        except User.DoesNotExist:
            pass
        except Account.DoesNotExist:
            pass
        return f"pk={self.pk} {company_name}-{user_identifier}"

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} pk={self.pk} user_id={self.user_id} account_id={self.account_id}>"  # type: ignore[attr-defined]


__all__ = ["UserProfile", "SmarterBaseModelManager", "SmarterBaseQuerySetWithPermissions", "user_administers_account"]
