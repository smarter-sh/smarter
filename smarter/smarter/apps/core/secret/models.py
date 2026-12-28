"""
The Secret model: the credentials that a customer's resources need, stored encrypted.

Many Smarter resources authenticate with another system: a SqlConnection has a password, and a Provider has an API
key. A manifest that contained the credential could not be kept in version control or shared. The credential is
therefore a resource of its own, a :class:`Secret`, and every other manifest refers to it by name.

**What it provides**

- **The model**: :class:`Secret` encrypts a value with :meth:`Secret.encrypt`, and decrypts it with
  :meth:`Secret.get_secret`.
- **Permissions**: :class:`SecretQuerySet` and :class:`SecretManager` determine which Secrets a user may read, and
  which a user's resources may use.

**Security**

- The database contains only the ciphertext. The encryption is Fernet, which is symmetric, with the key
  ``smarter_settings.platform_fernet_encryption_key``. Without the key, no Secret can be read.
- Nobody may read a Secret merely because it is shared with them, which differs from every other kind of resource.
  :class:`SecretQuerySet` explains the rule.
- Every call of :meth:`Secret.get_secret` sends the ``secret_accessed`` signal, which is logged.
"""

from typing import Optional, Union

# 3rd party stuff
from cryptography.fernet import Fernet
from django.contrib.auth.models import AnonymousUser, User
from django.db import models
from django.urls import reverse
from django.utils import timezone

# smarter stuff
from smarter.apps.core.account.models.account import Account
from smarter.apps.core.account.models.metadata_with_ownership import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    SmarterQuerySetWithPermissions,
)
from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.lib import logging
from smarter.lib.django import waffle

from .signals import (
    secret_accessed,
    secret_created,
    secret_edited,
)


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module's logger is enabled, by the waffle switch for account logging.

    :param level: The level of the message (unused).
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SecretQuerySet(SmarterQuerySetWithPermissions["Secret"]):
    """
    The queryset of :class:`Secret`, which restricts who may read a Secret to those who may manage it.

    The resources that the platform's own account shares, such as its Providers and example Plugins, are readable by
    every account. A Secret holds a credential, so its read permission is its ownership permission instead: a
    superuser reads every Secret, an account's administrators read their own and the account's shared ones, and any
    other user only their own. No account but the platform's reads the platform's Secrets, e.g. the provider API keys
    that ``manage.py initialize_providers`` uses.

    The rule holds whatever the caller does with the Secret. Cloning it, describing it, or attaching it to a resource
    that sends it to a URL of its owner's choosing cannot expose another account's credential.

    **Which method to use**

    - :meth:`with_read_permission_for`, for a Secret whose value the user could obtain through the operation.
    - :meth:`with_use_permission_for`, for a Secret that Smarter sends to an endpoint that Smarter itself determines.
    - Platform code that needs a Secret of the platform looks it up by its owner, rather than by a user's permissions,
      e.g. ``Secret.get_cached_object(name=..., user_profile=smarter_cached_objects.smarter_admin_user_profile)``.
    """

    def with_read_permission_for(self, user: Union[User, AnonymousUser, None]) -> "SecretQuerySet":
        """
        Return the Secrets that a user may read, which are the ones that the user may manage.

        ``with_ownership_permission_for()`` of the base class selects them.

        :param user: The user. Any other value, e.g. an ``AnonymousUser``, may read none.
        :returns: The Secrets that the user owns. For an account's administrator, also the shared Secrets of the
            account, and for a superuser, every Secret.
        """
        return self.with_ownership_permission_for(user)  # type: ignore[return-value]

    def with_use_permission_for(self, user: User) -> "SecretQuerySet":
        """
        Return the Secrets that a user's resources may use without revealing their values to the user.

        These are the Secrets that the read permission of other kinds of resources would include: the user's own, and
        the shared ones of the user's account and of the platform's account.

        Use it only where Smarter itself determines the endpoint that receives the credential, e.g. for the search API
        keys of WebsearchPlugins and ImageSearchPlugins, which every account's copy of the example plugins shares.
        Never use it to return a value to the user, to copy a Secret, or to attach one to a resource whose URL its
        owner chooses.

        :param user: The user who owns the resource.
        :returns: The Secrets that the resource may use.
        """
        return super().with_read_permission_for(user)  # type: ignore[return-value]


class SecretManager(MetaDataWithOwnershipModelManager["Secret"]):
    """
    The manager of :class:`Secret`, available as ``Secret.objects``.

    Every query that starts from it is a :class:`SecretQuerySet`, so the restricted read permission of Secrets applies
    to all code that uses the generic ``with_read_permission_for()``, such as the base class of the web console's
    lists. The manager adds :meth:`with_use_permission_for`, which the managers of other resources do not have.
    """

    def get_queryset(self) -> SecretQuerySet:
        """
        Return an unfiltered :class:`SecretQuerySet`.

        :returns: All Secrets.
        """
        return SecretQuerySet(self.model, using=self._db)

    def with_use_permission_for(self, user: User) -> SecretQuerySet:
        """
        Return the Secrets that a user's resources may use without revealing their values to the user.

        :param user: The user who owns the resource.
        :returns: The Secrets. See :meth:`SecretQuerySet.with_use_permission_for`, which also states when not to use
            it.
        """
        return self.get_queryset().with_use_permission_for(user)


class Secret(MetaDataWithOwnershipModel):
    """
    A password, an API key or another credential that Smarter keeps for a user, encrypted.

    An AI application has to sign in to other systems on its owner's behalf, and somebody has to store those
    credentials safely. In practice, a Secret might be:

    - the API key of an organization's account with OpenAI or another LLM provider;
    - the password of a company's sales database, which a plugin queries;
    - the access token of a CRM system, whose API an LLMClient calls;
    - a token that a user granted by signing in to another service with OAuth.

    **Why it is a resource of its own**

    A manifest contains the name of a Secret, never its value. People can therefore show each other their manifests,
    and commit them to a Git repository, without revealing a password. It also means that a credential is stored once:
    when the database's password changes, its owner updates one Secret, and every Connection that refers to it uses
    the new one.

    Smarter's own API keys are something else. A Secret lets Smarter sign in to another system. A
    :class:`~smarter.apps.core.drf.models.SmarterAuthToken` lets another program sign in to Smarter.

    A Secret is created by ``smarter apply``, by the web console, by App Builder, by the OAuth helpers in
    :mod:`smarter.apps.core.secret.oauth`, or by ``manage.py initialize_bootstrap_secrets``. Smarter finds the Secret
    that a manifest names with the functions in :mod:`smarter.apps.core.secret.utils`.

    The model has no field for the plain text. The caller encrypts the value with :meth:`encrypt`, and assigns the
    result to ``encrypted_value``. :meth:`get_secret` is the only method that returns the plain text.

    **Fields**

    - ``encrypted_value``: the ciphertext. It is as sensitive as the value itself to anyone who has the encryption
      key, so it is never logged.
    - ``expires_at``: the time at which the credential expires, or None if it does not. Smarter does not delete an
      expired Secret, and :meth:`get_secret` still returns its value. A caller that cares must call
      :meth:`is_expired`.
    - ``last_accessed``: the time at which the value was last read.
    - ``user_profile``: the owner. The name of a Secret is unique per owner.

    **Example**

    .. code-block:: python

        secret = Secret(
            name="crm_api_key",
            user_profile=user_profile,
            encrypted_value=Secret.encrypt("my-sensitive-api-key"),
        )
        secret.save()

        Secret.objects.get(pk=secret.pk).get_secret()  # "my-sensitive-api-key"
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        verbose_name = "Secret"
        verbose_name_plural = "Secrets"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="secret_secret_unique"),
        ]

    objects: SecretManager = SecretManager()

    last_accessed = models.DateTimeField(
        blank=True, editable=False, null=True, help_text="Timestamp of the last time the secret was accessed."
    )
    expires_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text="Timestamp indicating when the secret expires. If null, the secret does not expire.",
    )
    user_profile = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="secrets",
        help_text="Reference to the UserProfile associated with this secret.",
    )
    encrypted_value = models.BinaryField(help_text="Read-only encrypted representation of the secret's value.")

    @property
    def manifest_url(self) -> Optional[str]:
        """
        Return the URL of the page that shows the Secret's manifest in the web console.

        :returns: The path of the page, e.g. ``/secret/secrets/<hashed_id>/``.
        """
        # pylint: disable=C0415
        from .urls import SecretReverseNames

        return reverse(
            f"{SecretReverseNames.namespace}:{SecretReverseNames.detailview}",
            kwargs={"hashed_id": self.hashed_id},  # type: ignore
        )

    @property
    def ready(self) -> bool:
        """
        Whether the Secret can be used: it has an owner, and an encrypted value.

        The value is not decrypted, so a Secret that was encrypted with another key is also ready.

        :returns: True if the Secret is ready.
        """
        return super().ready and self.encrypted_value is not None

    def save(self, *args, **kwargs):
        """
        Save the Secret, whose value must already be encrypted.

        The method sends ``secret_created`` for a new Secret, and ``secret_edited`` for an existing one.

        :param args: Positional arguments of Django's ``save()``.
        :param kwargs: Keyword arguments of Django's ``save()``.
        :raises SmarterValueError: If ``name`` or ``encrypted_value`` is empty.
        """
        is_new = self.pk is None
        if not self.name or not self.encrypted_value:
            raise SmarterValueError(
                f"Name and encrypted_value are required fields. Got name: {self.name}, encrypted_value set: {bool(self.encrypted_value)}"
            )
        self.user_profile = self.user_profile
        super().save(*args, **kwargs)
        if is_new:
            secret_created.send(sender=self.__class__, secret=self)
        else:
            secret_edited.send(sender=self.__class__, secret=self)

    def get_secret(self, update_last_accessed=True) -> Optional[str]:
        """
        Decrypt and return the value.

        Every call sends the ``secret_accessed`` signal. By default, the call also records the time in
        ``last_accessed``, with a queryset ``update()`` rather than ``save()``: reading a Secret is not an edit, so it
        neither sends ``secret_edited`` nor invalidates the cached Secret.

        :param update_last_accessed: Whether to record the time. Pass False for a read on behalf of the platform, e.g.
            to compare values.
        :returns: The plain text, or None if the Secret has no value.
        :raises SmarterValueError: If the value cannot be decrypted, e.g. because the encryption key has changed.
        """
        try:
            if update_last_accessed:
                # a queryset update, rather than save(): reading a secret is not an edit, so it
                # neither sends secret_edited nor invalidates and reloads the secret's cached objects.
                self.last_accessed = timezone.now()
                Secret.objects.filter(pk=self.pk).update(last_accessed=self.last_accessed)
            secret_accessed.send(sender=self.__class__, secret=self, user_profile=self.user_profile)
            fernet = self.get_fernet()
            if self.encrypted_value:
                # a BinaryField may be read as a memoryview.
                return fernet.decrypt(bytes(self.encrypted_value)).decode()
            return None
        except Exception as e:
            raise SmarterValueError(f"Failed to decrypt the secret: {str(e)}") from e

    def is_expired(self) -> bool:
        """
        Return whether the Secret's expiration time has passed.

        An ``expires_at`` without a time zone is interpreted in Django's current time zone.

        :returns: True if the Secret has expired, or False if it has not, or never expires.
        """
        if not self.expires_at:
            return False
        expiration = timezone.make_aware(self.expires_at) if timezone.is_naive(self.expires_at) else self.expires_at
        return timezone.now() > expiration

    def __str__(self) -> str:
        """
        Return the name of the Secret, which doesn't reveal its value.

        :returns: The name, or ``no name - <user profile>`` if it isn't set.
        """
        name = str(self.name)
        if name:
            return name
        # Operator precedence makes this "no name - <user profile>"; the "no user profile" fallback
        # of the original expression is never reached, because that string is never empty.
        return "no name" + " - " + str(self.user_profile)

    @classmethod
    def encrypt(cls, value: Optional[str]) -> bytes:
        """
        Encrypt a value, for the ``encrypted_value`` field.

        The result differs each time, even for the same value, so two ciphertexts cannot be compared. To find out
        whether a value has changed, compare the plain text.

        :param value: The plain text.
        :returns: The ciphertext.
        :raises SmarterValueError: If the value is empty or is not a string.
        :raises SmarterConfigurationError: If the platform has no encryption key.
        """
        if not value or not isinstance(value, str):
            raise SmarterValueError("Value must be a non-empty string")

        fernet = cls.get_fernet()
        retval = fernet.encrypt(value.encode())
        return retval

    @classmethod
    def get_fernet(cls) -> Fernet:
        """
        Return the Fernet object that encrypts and decrypts every Secret of the platform.

        Its key is ``smarter_settings.platform_fernet_encryption_key``.

        :returns: The Fernet object.
        :raises SmarterConfigurationError: If the platform has no encryption key.
        """
        encryption_key = smarter_settings.platform_fernet_encryption_key.get_secret_value()
        if not encryption_key:
            raise SmarterConfigurationError(
                "Encryption key not found in settings. Please set smarter.common.conf.settings.fernet_encryption_key"
            )
        fernet = Fernet(encryption_key)
        return fernet

    # pylint: disable=W0221
    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        user: Optional[User] = None,
        user_profile: Optional[UserProfile] = None,
        account: Optional[Account] = None,
        **kwargs,
    ) -> "Secret":
        """
        Return a Secret from the cache, or from the database if it is not cached.

        Identify the Secret by its primary key, or by its name and its owner:

        .. code-block:: python

            Secret.get_cached_object(pk=123)
            Secret.get_cached_object(name="openai_api_key", user_profile=user_profile)
            Secret.get_cached_object(name="openai_api_key", account=account)

        :param args: Positional arguments of the base class's method.
        :param invalidate: Whether to discard the cached Secret first.
        :param pk: The Secret's primary key.
        :param name: The Secret's name.
        :param user: The user who owns the Secret.
        :param user_profile: The user profile that owns the Secret.
        :param account: The account whose Secret it is.
        :param kwargs: Keyword arguments of the base class's method.
        :returns: The Secret.
        :raises Secret.DoesNotExist: If there is no such Secret. The base class's method returns None instead.
        """
        logger.debug(
            "called with pk: %s, name: %s, user: %s, user_profile: %s, account: %s, invalidate: %s",
            pk,
            name,
            user,
            user_profile,
            account,
            invalidate,
        )

        retval = super().get_cached_object(
            *args,
            invalidate=invalidate,
            pk=pk,
            name=name,
            user=user,
            user_profile=user_profile,
            account=account,
            **kwargs,
        )
        if isinstance(retval, Secret):
            return retval
        logger.debug(
            "did not return a Secret instance. Got: %s. Raising DoesNotExist.",
            type(retval),
        )
        raise Secret.DoesNotExist(
            f"Secret with pk={pk}, name={name}, user_profile={user_profile}, account={account} does not exist."
        )


__all__ = ["Secret", "SecretManager", "SecretQuerySet"]
