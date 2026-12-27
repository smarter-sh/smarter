"""
The UserProfile model itself: its fields, its image, and what happens when a person joins an account.

:class:`UserProfile` extends :class:`~smarter.apps.core.account.models.user_profile.lookups.UserProfileLookups`, which
has the cached lookups. The rest of the model is here. Saving a new profile also makes the person a contact of the
account, which sends them the welcome email.
"""

from urllib.parse import urljoin

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.templatetags.static import static

from smarter.apps.core.account.models.account import Account
from smarter.apps.core.account.models.account_contact import AccountContact
from smarter.apps.core.account.signals import new_user_created
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .administrators import user_administers_account
from .image import DEFAULT_PROFILE_IMAGE, profile_image_upload_to
from .lookups import UserProfileLookups

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class UserProfile(UserProfileLookups):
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
      The console's sign-up stores the language of the sign-up request (see
      :func:`~smarter.apps.core.account.models.user_profile.active_language`).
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

        See :func:`~smarter.apps.core.account.models.user_profile.user_administers_account`.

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
        :raises SmarterValueError: If the user or the account is None, or if either differs from that of the saved
            profile. Nothing is saved then.
        """
        logger.debug(
            "called for UserProfile with user: %s and account: %s",
            self.user,
            self.account,
        )
        is_new = self.pk is None

        if self.user is None or self.account is None:
            raise SmarterValueError("User and Account cannot be null")
        if not is_new:
            self._refuse_new_user_or_account()
        super().save(*args, **kwargs)
        if is_new:
            # ensure that at least one person is on the account contact list
            is_primary = AccountContact.objects.filter(account=self.account, is_primary=True).count() == 0
            self.add_to_account_contacts(is_primary=is_primary)
            new_user_created.send(sender=self.__class__, user_profile=self)

    def _refuse_new_user_or_account(self) -> None:
        """
        Check that this profile still has the user and the account with which it was saved.

        The profile owns resources, which would move to the new user or account with it.

        :raises SmarterValueError: If the user or the account differs from the saved one.
        """
        saved = UserProfile.objects.filter(pk=self.pk).values("user_id", "account_id").first()
        if saved is None:
            # a row with a chosen primary key, which isn't in the database yet.
            return
        if saved["user_id"] != self.user.pk or saved["account_id"] != self.account.pk:
            raise SmarterValueError("Cannot change the account or user of an existing UserProfile")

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
        """
        Return a representation for debugging, which contains only ids and thus no personal data.

        :returns: The representation.
        """
        return f"<{self.__class__.__name__} pk={self.pk} user_id={self.user_id} account_id={self.account_id}>"  # type: ignore[attr-defined]


__all__ = [
    "UserProfile",
]
