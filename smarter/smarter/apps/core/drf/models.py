"""
The API key: how a program, rather than a person, gets access to Smarter.

The Smarter CLI, a company's website and a student's notebook all call Smarter without anyone at a login page. Each has
an API key, which acts as its owner and can be limited, watched and revoked on its own. This module defines the key and
stores it safely.

**What it provides**

- :class:`SmarterAuthToken` is an API key: its owner, its limits, and the digest of its token. Its docstring explains
  the concept. Start there.
- :class:`SmarterAuthTokenManager` is its manager, whose ``create()`` generates the token.
- :class:`SmarterAuthTokenTag` is a tag of a key, such as the name of a team or a client.
- :func:`cached_auth_tokens` returns a user's keys from the cache, and :func:`invalidate_cached_auth_tokens` discards
  them.

**How it works**

For example, a user gives an API key to the chat window of their website:

1. The web console calls ``SmarterAuthToken.objects.create()``, which generates a random token, and saves its digest and
   its first characters. It returns the token, which the user copies into the website's configuration.
2. The website sends the token with each request. :mod:`smarter.apps.core.platform.api.token_authentication` finds the
   key whose digest matches the token's, and checks its limits, for example with
   :meth:`SmarterAuthToken.allows_address`.
3. The request then runs with the permissions of the key's owner, and ``last_used_at`` records that the key is in use.

**Rules**

- The token can't be recovered from the database. Whoever loses it needs a new key.
- The digest is the primary key of the table, and ``token_key`` is the beginning of the token. Never log either of them,
  or show the digest: refer to a key by its ``key_id``.
- The table is an extension of knox's ``AuthToken``, which `django-rest-knox
  <https://github.com/jazzband/django-rest-knox>`_ uses to authenticate tokens. An API key therefore also has a row in
  knox's table.
"""

import hmac
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Optional

from cache_results import cache_results
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone
from knox import crypto
from knox.models import AuthToken
from knox.settings import CONSTANTS
from taggit.managers import TaggableManager
from taggit.models import TaggedItemBase

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    User,
    UserProfile,
)
from smarter.common.exceptions import (
    SmarterBusinessRuleViolationError,
    SmarterValueError,
)
from smarter.common.utils import mask_email, to_snake_case
from smarter.common.utils.networks import address_in_networks, normalized_networks
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator

if TYPE_CHECKING:
    from smarter.apps.core.account.models.metadata_with_ownership import (
        SmarterQuerySetWithPermissions,
    )

logger = logging.getSmarterLogger(__name__)

###############################################################################
# API Key Management
###############################################################################


LAST_USED_RESOLUTION = timedelta(minutes=1)
"""
The precision of an API key's ``last_used_at``.

Every authenticated request uses its key, so the time is saved at most once in this interval for each key, not with
every request.
"""


class SmarterAuthTokenManager(MetaDataWithOwnershipModelManager["SmarterAuthToken"]):
    """
    The manager of API keys, whose :meth:`create` generates the token of a new key.

    It is ``SmarterAuthToken.objects``, and combines two others. From Smarter's manager of owned resources, it inherits
    the querysets that are limited to what a user may read or manage, such as ``with_read_permission_for()``. The
    generation of the token is that of knox's ``AuthTokenManager``.

    Every new key must be created with :meth:`create`, whether it is for the web console, a manifest or ``manage.py``. A
    row that is saved without it has no digest of a token, so nothing can authenticate with it. Note that :meth:`create`
    returns two values, unlike that of other Django managers.
    """

    # knox's AuthTokenManager.create() takes the owner and returns the row with its plain token,
    # so the override is intended.
    def create(  # type: ignore[override]
        self,
        user: User,
        expiry=None,
        prefix=None,
        name: Optional[str] = None,
        description: Optional[str] = None,
        is_active: bool = True,
        tags: Optional[Iterable[str]] = None,
        **kwargs,
    ) -> tuple["SmarterAuthToken", str]:
        """
        Create and save a new API key for a user, and return it with its token.

        Only the digest of the token is stored, so this is the only time that the token is available.

        :param user: The owner of the key.
        :param expiry: How long the key is valid, as a timedelta, or None if it never expires.
        :param prefix: Text with which the token begins. It is empty by default.
        :param name: The name of the key, which is required.
        :param description: What the key is for.
        :param is_active: Whether the key can be used.
        :param tags: The names of the key's tags.
        :param kwargs: Other fields of the model, such as ``user_profile`` and ``resource_scope``.
        :returns: The saved key, and the token in plaintext, which must never be logged.
        :raises SmarterBusinessRuleViolationError: If ``user_profile`` is missing or belongs to another user, unless the
            owner is a superuser.
        :raises SmarterValueError: If ``name`` is None.
        """
        if name is None:
            raise SmarterValueError("An API key needs a name.")
        prefix = prefix or ""
        token = prefix + crypto.create_token_string()
        token_key = token[: CONSTANTS.TOKEN_KEY_LENGTH]
        digest = crypto.hash_token(token)
        if expiry is not None:
            expiry = timezone.now() + expiry

        auth_token = self.model(
            token_key=token_key,
            digest=digest,
            user=user,
            expiry=expiry,
            name=name,
            description=description,
            is_active=is_active,
            **kwargs,
        )
        # a tag is a row that refers to the key's, so it is saved after it.
        with transaction.atomic():
            auth_token.save()
            if tags:
                auth_token.tags.set(tags)
        # never log token_key: it is the first characters of the token itself.
        logger.info(
            "created API key %s (%s) for user %s, expiring %s",
            auth_token.name,
            auth_token.key_id,
            user,
            expiry,
        )
        return auth_token, token


class SmarterAuthTokenTag(TaggedItemBase):
    """
    One tag of one API key, by which the owner groups keys, for example those of a team, a client or an environment.

    Django creates a row for each tag when code calls ``api_key.tags.set(["website", "acme"])``. Other code reads the
    names with :attr:`SmarterAuthToken.tags_list`, and doesn't need this class.

    The other resources use taggit's own ``TaggedItem``, which identifies a resource by an integer. The primary key of
    an API key is a string, the digest of its token, so its tags need a table of their own. ``content_object_id`` is
    therefore a digest: never log or show it. The string form of a tag contains the key's public ``key_id`` instead.
    """

    content_object = models.ForeignKey("SmarterAuthToken", on_delete=models.CASCADE, related_name="tagged_items")

    # pylint: disable=C0115
    class Meta:
        verbose_name = "API Key tag"
        verbose_name_plural = "API Key tags"
        constraints = [
            models.UniqueConstraint(fields=["content_object", "tag"], name="drf_smarterauthtokentag_unique"),
        ]

    def __str__(self) -> str:
        """Return the tag's name and the key's public id, never its digest."""
        return f"{self.tag.name} ({self.content_object.key_id})"


class SmarterAuthToken(AuthToken, MetaDataWithOwnershipModel):  # type: ignore[django-manager-missing]
    """
    A Smarter API key: a password that a program uses, instead of a person, to call Smarter.

    A person signs in to the web console with a username and password. A program can't, so its owner creates an API
    key for it, and the program sends the key with every request. In practice, an API key might belong to:

    - the Smarter CLI on a developer's laptop;
    - a company's website, which sends its visitors' questions to an LLMClient;
    - a nightly script that applies manifests from a Git repository;
    - a student, whose homework calls a Proxy from a Python notebook.

    Give each program its own key. If a laptop is stolen or a script leaks its key, the owner deactivates that one
    key, and everything else continues to work.

    **What a key may do**

    A key acts as its owner, in one account: the account of its ``user_profile``. It gives the owner's own permissions
    there, and nothing more. Its owner can restrict it further:

    - ``resource_scope`` limits it to one resource. For example, a key for a class assignment can call one Proxy, and
      is useless for everything else.
    - ``allowed_networks`` limits it to certain networks, such as a company's servers, so that a stolen key doesn't
      work elsewhere.
    - ``is_active`` turns it off, and on again.
    - A :class:`~smarter.apps.core.account.models.Budget` limits what it may spend, as for any resource. Requests that
      the key authenticates are charged to its :attr:`record_locator`.

    **The token is shown once**

    ``objects.create()`` returns the key and its token, which is the secret text that the program sends. Smarter
    stores only a digest of the token, so nobody can read it again later. If it is lost, create a new key.

    **Fields**

    - ``user`` and ``user_profile``: the owner, and the owner's place in the account in which the key acts. A profile
      of another user raises a ``SmarterBusinessRuleViolationError``, unless the key's user is a superuser.
    - ``key_id``: the key's public identifier, which is safe to show in a URL or a log. The primary key is the token's
      digest, which isn't.
    - ``name``: the key's name, in snake_case. :meth:`save` converts any other name, so that ``smarter get`` and
      ``smarter describe`` report the same one.
    - ``description`` and ``tags``: what the key is for. The tags are in a table of their own,
      :class:`SmarterAuthTokenTag`.
    - ``is_active``: whether the key can be used.
    - ``last_used_at``: when the key was last used, to within :data:`LAST_USED_RESOLUTION`. An old date suggests that
      the key can be deleted.
    - ``resource_scope``: the record locator of the one resource that the key may call, or empty for the whole Smarter
      API. Token authentication refuses a scoped key, unless its caller allows scoped keys and then checks
      :meth:`allows`.
    - ``allowed_networks``: a list of CIDR ranges, such as ``203.0.113.0/24``, or empty for anywhere. Token
      authentication checks it with :meth:`allows_address`.

    **Who may see a key**

    A key is never shared, so ``sharing`` is None. Only its owner, the administrators of its account and superusers can
    see that it exists. Other members of the account can't (:meth:`restrict_readable`).

    **Students have one key**

    In an account with ``has_students``, a student has at most one active key. Creating or activating one deletes the
    student's others in that account (:meth:`replace_student_keys`).

    **Example**

    .. code-block:: python

        api_key, token = SmarterAuthToken.objects.create(
            user=user_profile.user,
            user_profile=user_profile,
            name="website_chat",
            description="The chat window of www.example.com",
        )
        # token is the text to give to the program, this once.

        api_key.deactivate()  # the program can no longer call Smarter
    """

    objects = SmarterAuthTokenManager()

    # pylint: disable=C0115
    class Meta:
        verbose_name = "API Key"
        verbose_name_plural = "API Keys"

    #: An api key has no sharing: its account's administrators manage it, whoever owns it. None removes the
    #: inherited field, and :meth:`restrict_readable` hides the key from everyone else.
    sharing = None  # type: ignore[assignment]

    key_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    last_used_at = models.DateTimeField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    tags = TaggableManager(
        through=SmarterAuthTokenTag,
        blank=True,
        help_text="Tags for categorizing and organizing this resource.",
    )
    resource_scope = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_index=True,
        help_text=(
            "The record locator of the one resource that this key may call, e.g. a Proxy's. "
            "Empty for a key that may call the whole Smarter API."
        ),
    )

    allowed_networks = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "The networks, as CIDR ranges such as 203.0.113.0/24 or 2001:db8::/32, that this key may be used from. "
            "Empty for anywhere."
        ),
    )

    @classmethod
    def restrict_readable(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Hide every API key that the user may not manage, because a key is a credential and not a shared resource.

        The base class hides the resources that are marked as private. A key has no such mark, so without this method
        the members of an account could read each other's keys.

        :param queryset: The keys of the accounts that the user may read.
        :param user: The user.
        :returns: The user's own keys, and those of the accounts that they administer. A superuser reads all of them.
        """
        return queryset.with_ownership_permission_for(user)

    def is_visible_to(self, user: Optional[object]) -> bool:
        """
        Return whether the key may be shown to a user.

        :param user: The user, or an anonymous user.
        :returns: True for the key's owner, an administrator of its account and a superuser. An anonymous user may see
            no key, although the base class shows them the resources of a kind that can't be shared.
        """
        if not isinstance(user, User):
            return False
        return super().is_visible_to(user)

    def allows_address(self, address: Optional[str]) -> bool:
        """
        Return whether the key may be used from an address.

        :param address: The client address of the request, or None if it isn't known.
        :returns: True if the key has no :attr:`allowed_networks`, or if one of them contains the address. An unknown or
            malformed address is in none of them.
        """
        if not self.allowed_networks:
            return True
        allowed = address_in_networks(address, self.allowed_networks)
        return allowed

    @property
    def is_scoped(self) -> bool:
        """
        Return whether the key may call only one resource, its :attr:`resource_scope`.

        :returns: True if the key has a scope.
        """
        return bool(self.resource_scope)

    def allows(self, resource_locator: str) -> bool:
        """
        Return whether the key's scope permits a call to a resource.

        It doesn't check the permissions of the key's owner.

        :param resource_locator: The resource's record locator.
        :returns: True if the key has no scope, or if its scope is this resource.
        """
        if not self.is_scoped:
            return True
        return self.resource_scope == resource_locator

    @property
    def record_locator(self) -> str:
        """
        Return the record locator, which is derived from ``key_id``.

        The primary key of a knox AuthToken is a digest string, not an integer id,
        so the TimestampedModel hashed_id-based record locator cannot be used.

        :returns: The locator, e.g. ``smarterauthtoken-d55cfbe5-89ec-4c11-90b9-3e9ec4bbbd85``.
        """
        return f"{self.__class__.__name__.lower()}-{self.key_id}"

    @property
    def tags_list(self) -> list[str]:
        """
        Return the tag names, in alphabetical order.

        The other resources cache theirs by primary key. A key's is its digest, which must not be in a cache key or a
        log entry, so its tags are read from the database, or from a queryset's ``prefetch_related("tags")``.

        :returns: The tag names.
        """
        names = [tag.name for tag in self.tags.all()]
        return sorted(names)

    def invalidate_tags_list(self) -> None:
        """Do nothing: :attr:`tags_list` is not cached."""

    @classmethod
    def get_object_by_locator(cls, locator: str) -> Optional["SmarterAuthToken"]:
        """
        Return the SmarterAuthToken that a locator from :attr:`record_locator` identifies.

        :param locator: The record locator.
        :returns: The API key, or None if the locator is malformed or no key has its ``key_id``.
        """
        prefix = f"{cls.__name__.lower()}-"
        if not locator.startswith(prefix):
            return None
        try:
            return cls.objects.get(key_id=uuid.UUID(locator[len(prefix) :]))
        except (ValueError, cls.DoesNotExist):
            return None

    # TimestampedModel declares id as an int, the primary key of a normal row. This token's id is
    # deliberately its key_id string, so the override is intended.
    @property
    def id(self) -> str:  # type: ignore[override]  # pylint: disable=invalid-name  # pyright: ignore[reportIncompatibleVariableOverride]
        """
        Return the key's public identifier, its ``key_id``, as a string.

        A knox ``AuthToken`` has no integer id: its primary key is its digest. The API, the URLs and the web console
        identify a key by its ``key_id`` instead.

        :returns: The ``key_id``, e.g. ``d55cfbe5-89ec-4c11-90b9-3e9ec4bbbd85``.
        """
        return str(self.key_id)

    @property
    def hashed_id(self) -> str:  # type: ignore[override]
        """
        Return the key's public identifier, which is the same as :attr:`id`.

        :returns: The ``key_id``, as a string.
        """
        return self.id

    def clone_with_token(
        self,
        new_name: Optional[str] = None,
        new_version: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> tuple["SmarterAuthToken", str]:
        """
        Create a new API key with the metadata of this one, and return it with its token.

        The new key has its own token, digest and ``key_id``, and keeps this key's resource scope, allowed networks and
        expiry, so that cloning never extends what a key may call, from where, or until when.

        The caller must show the token to the new key's owner, because it can't be read later: only its digest is
        saved. The token is a credential, so it must never be logged or journaled.

        :param new_name: The name of the new key. Defaults to this key's name with the suffix ``_clone``.
        :param new_version: The version of the new key. Defaults to this key's version.
        :param user_profile: The profile of the new key's owner. Defaults to that of this key.
        :returns: The new key, and its secret token.
        """
        user_profile = user_profile or self.user_profile
        # create() takes how long the key is valid, not until when. An expired key's remaining time is negative, so its
        # clone has expired too.
        remaining_time = None
        if self.expiry is not None:
            remaining_time = self.expiry - timezone.now()
        clone, token = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=user_profile.user,
            user_profile=user_profile,
            expiry=remaining_time,
            name=new_name or f"{self.name}_clone",
            description=self.description,
            version=new_version or self.version,
            annotations=self.annotations,
            tags=self.tags_list,
            is_active=self.is_active,
            resource_scope=self.resource_scope,
            allowed_networks=self.allowed_networks,
        )
        return clone, token

    def clone(
        self,
        new_name: Optional[str] = None,
        new_version: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> "SmarterAuthToken":
        """
        Create a new API key with the metadata of this one, and discard its token.

        Every kind of resource has a method with this name, which returns only the new resource. Nobody can sign in with
        a key whose token was discarded, so use :meth:`clone_with_token` for a key that somebody will use.

        :param new_name: The name of the new key. Defaults to this key's name with the suffix ``_clone``.
        :param new_version: The version of the new key. Defaults to this key's version.
        :param user_profile: The profile of the new key's owner. Defaults to that of this key.
        :returns: The new key.
        """
        clone, _ = self.clone_with_token(new_name=new_name, new_version=new_version, user_profile=user_profile)
        return clone

    def validate_token(self, token: str) -> bool:
        """
        Return whether a token is this API key's token, which is stored only as its digest.

        :param token: The plain token.
        :returns: True if the token's key and hash match this key's ``token_key`` and ``digest``.
        """
        if not token or token[: CONSTANTS.TOKEN_KEY_LENGTH] != self.token_key:
            return False
        return hmac.compare_digest(crypto.hash_token(token), self.digest)

    @property
    def identifier(self) -> str:
        """
        Return the digest of the token, masked for logging.

        :returns: The masked digest.
        """
        return self.mask_string(self.digest)

    @property
    def manifest_url(self) -> Optional[str]:
        """
        Return the URL of the page that shows the key's manifest in the web console.

        :returns: The path, which contains the ``key_id``, e.g. ``/authtoken/d55cfbe5-89ec-4c11-90b9-3e9ec4bbbd85/``.
        """
        # pylint: disable=C0415
        from .urls import AuthTokenReverseNames

        return reverse(
            f"{AuthTokenReverseNames.namespace}:{AuthTokenReverseNames.detailview}",
            kwargs={"authtoken_id": self.key_id},
        )

    def save(self, *args, **kwargs):
        """
        Save the API key, after checking its owner and normalizing its fields.

        The name is converted to snake_case, each of :attr:`allowed_networks` to its canonical form, and a missing
        ``created`` is set to the current time. If the key becomes active in a course's account, the owner's other keys
        in that account are deleted: see :meth:`replace_student_keys`.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        :raises SmarterBusinessRuleViolationError: If the key's profile is missing, or belongs to another user.
        :raises ValueError: If one of :attr:`allowed_networks` is neither a CIDR range nor an address.
        """
        self.allowed_networks = normalized_networks(self.allowed_networks or [])
        self.check_owner_profile()
        # a new key, or one that is activated again, whoever does it: the console, a manifest or the Django admin.
        was_active = SmarterAuthToken.objects.filter(pk=self.pk, is_active=True).exists()
        becomes_active = self.is_active and not was_active
        # knox's AuthToken, which defines created, has no type information.
        if self.created is None:  # type: ignore[has-type]
            self.created = timezone.now()
        if isinstance(self.name, str) and self.name and not SmarterValidator.is_valid_snake_case(self.name):
            snake_case_name = to_snake_case(self.name)
            logger.warning(
                ".%s.save(): name %s was not in snake_case. Converted to snake_case: %s",
                self.__class__.__name__,
                self.name,
                snake_case_name,
            )
            self.name = snake_case_name
        with transaction.atomic():
            super().save(*args, **kwargs)
            if becomes_active:
                self.replace_student_keys()

    def check_owner_profile(self) -> None:
        """
        Check that the key acts in an account of its owner, i.e. that its profile is the owner's.

        A superuser may act in every account, so a superuser's key may have the profile of another user.

        :raises SmarterBusinessRuleViolationError: If the profile is missing, or belongs to another user.
        """
        if self.user.is_superuser:
            return
        if self.user_profile_id is None:  # type: ignore[attr-defined]
            raise SmarterBusinessRuleViolationError("An API key needs its owner's profile, for the account it acts in.")
        if self.user_profile.user_id != self.user_id:  # type: ignore[attr-defined]
            raise SmarterBusinessRuleViolationError(
                "An API key acts in one of its owner's accounts, not another user's."
            )

    def replace_student_keys(self) -> None:
        """
        Delete the owner's other API keys in the same account, if it is the account of a course.

        :meth:`save` calls it when this key becomes active, so a student has at most one active key: a new one replaces
        the old. The student's keys in other accounts are kept.
        """
        if not self.user_profile.account.has_students:
            return
        others = SmarterAuthToken.objects.filter(user_profile_id=self.user_profile_id)  # type: ignore[attr-defined]
        # each key is deleted by itself, which sends the signals that detach its budgets and clear its caches.
        for other in others.exclude(pk=self.pk):
            key_id = other.key_id
            other.delete()
            logger.info("deleted API key %s, which the student's key %s replaces", key_id, self.key_id)

    def activate(self):
        """Turn the API key on, and save it.

        In a course's account, this deletes the student's other keys.
        """
        self.is_active = True
        self.save()

    def deactivate(self):
        """Turn the API key off, and save it.

        Requests with its token are then refused, until it is activated again.
        """
        self.is_active = False
        self.save()

    def toggle_active(self):
        """Turn the API key off if it is active, or on if it isn't, and save it."""
        self.is_active = not self.is_active
        self.save()

    def last_used_is_stale(self, now: datetime) -> bool:
        """
        Return whether ``last_used_at`` is older than :data:`LAST_USED_RESOLUTION`.

        :param now: The current, timezone-aware time.
        :returns: True if the key was never used, or was last used longer ago than the resolution.
        """
        if self.last_used_at is None:
            return True
        age = now - self.last_used_at
        is_stale = age > LAST_USED_RESOLUTION
        return is_stale

    def accessed(self) -> None:
        """
        Set ``last_used_at`` to the current time, and save the key.

        Nothing is saved if the key was already used within :data:`LAST_USED_RESOLUTION`.
        """
        now = timezone.now()
        if self.last_used_is_stale(now):
            self.last_used_at = now
            self.save()

    @classmethod
    def get_cached_objects(
        cls,
        invalidate: Optional[bool] = False,
        user_profile: Optional[UserProfile] = None,
        taggit: bool = True,
        *,
        user: Optional[User] = None,
        name: Optional[str] = None,
        **kwargs,
    ) -> models.QuerySet["SmarterAuthToken"]:
        """
        Return the API keys of a user profile's user, optionally only those with a name, from the cache.

        The results are cached by :func:`cached_auth_tokens`, and invalidated whenever an API key
        is saved or deleted (see :mod:`smarter.apps.core.drf.receivers`).

        :param invalidate: If True, drop the cached result for this user profile and name first.
        :param user_profile: The user profile whose user's API keys are returned.
        :param taggit: Accepted for the base class's signature, and ignored.
        :param user: The user whose API keys are returned, used if ``user_profile`` is not given.
        :param name: If given, only the API keys with this name are returned.
        :param kwargs: Accepted for compatibility with the base class, and ignored.
        :returns: A queryset of the matching API keys, or every API key if neither
            ``user_profile`` nor ``user`` is given.
        """
        if user_profile is None and user is not None:
            user_profile = UserProfile.get_cached_object(user=user)

        if user_profile is None:
            return super().get_cached_objects(invalidate=invalidate)  # type: ignore[return-value]

        if invalidate:
            cached_auth_tokens.invalidate(user_profile.id, name)

        auth_tokens = cached_auth_tokens(user_profile.id, name)
        return auth_tokens

    def __str__(self) -> str:
        """
        Return the key's name, masked username and masked digest.

        It is written to logs, so the username, which is often an email address, is masked.
        """
        username = mask_email(str(self.user))
        return f"{self.name} ({username}) {self.identifier}"


@cache_results(SmarterAuthToken.cache_expiration)
def cached_auth_tokens(user_profile_id: int, name: Optional[str]) -> models.QuerySet[SmarterAuthToken]:
    """
    Return the API keys of a user profile's user, optionally only those with a name.

    An API key belongs to a user, so every profile of the user sees the same keys.
    :func:`invalidate_cached_auth_tokens` drops the results of each of them.

    :param user_profile_id: The id of the user profile, part of the cache key.
    :param name: The name of the API keys, or None for all of them, part of the cache key.
    :returns: A queryset of the matching API keys.
    """
    user_ids = UserProfile.objects.filter(pk=user_profile_id).values_list("user_id", flat=True)
    queryset = SmarterAuthToken.objects.select_related(
        "user_profile", "user_profile__account", "user_profile__user"
    ).filter(user_id__in=user_ids)
    if name is not None:
        queryset = queryset.filter(name=name)
    return queryset


def invalidate_cached_auth_tokens(user_id: int, names: Iterable[Optional[str]]) -> None:
    """
    Drop the cached API keys of every profile of a user, for all names and for each of ``names``.

    :param user_id: The id of the user whose API keys changed.
    :param names: The names to drop, e.g. a key's new and old name. None and blank names are skipped.
    """
    user_profile_ids = UserProfile.objects.filter(user_id=user_id).values_list("pk", flat=True)
    for user_profile_id in user_profile_ids:
        cached_auth_tokens.invalidate(user_profile_id, None)
        for name in names:
            if name:
                cached_auth_tokens.invalidate(user_profile_id, name)
