"""
The conversion of a Secret manifest into a stored, encrypted credential, and back.

A manifest contains a password in plain text. The database must contain only its ciphertext. Between the two is
:class:`SecretTransformer`, which encrypts the value, finds out whether the user already has a Secret of that name,
and creates or updates it. In the other direction, it builds a manifest from a stored Secret.

:class:`~smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker` creates one for each command that concerns
a particular Secret. The broker is responsible for the commands and their responses, and the transformer for the
Secret itself.

**How it works**

For example, a user applies the manifest of ``crm_api_key`` a second time, with a new key:

1. The broker creates a transformer from the user's profile and the validated manifest.
2. :meth:`SecretTransformer.create` looks for a Secret of that name among the user's own. It finds one, and therefore
   calls :meth:`SecretTransformer.update`.
3. :meth:`SecretTransformer.manifest_to_django_orm` encrypts the new key, and returns the values of the model's
   fields.
4. The transformer saves the Secret and its tags, and sends the signals that the app logs.

**What it provides**

- :class:`SecretTransformer` does the work.
- :class:`SecretSerializer` is a serializer of every field of the model, for internal use. It isn't the one that the
  API returns, :class:`smarter.apps.core.secret.serializers.SecretSerializer`.
- :class:`SmarterSecretTransformerError` is raised if the transformer can't be used as requested.
"""

# python stuff
from datetime import datetime
from typing import Optional

import yaml

# 3rd party stuff
from rest_framework import serializers

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.manifest.enum import SAMSecretSpecKeys
from smarter.apps.core.secret.manifest.models.secret.const import MANIFEST_KIND
from smarter.apps.core.secret.manifest.models.secret.metadata import SAMSecretMetadata

# smarter stuff
from smarter.apps.core.secret.manifest.models.secret.model import SAMSecret
from smarter.apps.core.secret.manifest.models.secret.spec import (
    SAMSecretSpec,
    SAMSecretSpecConfig,
    is_masked_value,
)
from smarter.apps.core.secret.manifest.models.secret.status import SAMSecretStatus
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.signals import (
    secret_deleted,
    secret_initializing,
    secret_ready,
    secret_saved,
    secret_updated,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.exceptions import SmarterException
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import mask_string
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module's logger is enabled, by the waffle switch for account logging.

    :param level: The level of the message (unused).
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

SMARTER_API_MANIFEST_COMPATIBILITY = [SmarterApiVersions.V1]
SMARTER_API_MANIFEST_DEFAULT_VERSION = SmarterApiVersions.V1
READ_ONLY_FIELDS = ["id", "user_profile", "last_accessed", "created_at", "modified_at"]


class SmarterSecretTransformerError(SmarterException):
    """
    Raised when a :class:`SecretTransformer` receives contradictory or insufficient information.

    For example, it was created without a name, a manifest or a Secret, or with the id of a Secret that doesn't exist.
    It usually means that the calling code is wrong. The broker returns the message to the client if it occurs while a
    manifest is being applied. A manifest of another kind, or of an unknown API version, may raise
    :class:`~smarter.lib.manifest.exceptions.SAMValidationError` instead.
    """


class SecretSerializer(serializers.ModelSerializer):
    """
    Every field of a Secret, including the encrypted value, for use inside the platform only.

    :attr:`SecretTransformer.secret_serializer` creates it. The API and the web console must use
    :class:`smarter.apps.core.secret.serializers.SecretSerializer`, which lists its fields one by one and omits the
    value. The ciphertext can't be read without the platform's encryption key, but it has no purpose outside the
    database either.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = Secret
        fields = "__all__"
        read_only_fields = ("user_profile", "last_accessed", "created_at", "modified_at")


class SecretTransformer(SmarterHelperMixin):
    """
    Creates, updates and reads one user's Secret, on behalf of the broker that handles its manifest.

    It joins the two forms of a credential: the manifest, in which the user wrote it in plain text, and the
    :class:`~smarter.apps.core.secret.models.Secret`, in which it is stored encrypted. Its properties, such as
    :attr:`name`, :attr:`value` and :attr:`expires_at`, describe the credential regardless of which of the two is
    available. If both are, the manifest usually takes precedence, because it is what the user wants.

    **Creating one**

    It requires a ``user_profile``, and something that identifies the Secret: a ``name``, a ``manifest``, a
    ``secret_id``, a ``secret``, or ``data``, which is a manifest as a dictionary.

    **Methods**

    - :meth:`create` saves the manifest as a new Secret, or updates the one that exists.
    - :meth:`update`, :meth:`save` and :meth:`delete` change an existing Secret.
    - :meth:`to_json`, :attr:`data` and :attr:`yaml` return the manifest with a masked value.

    **Example**

    .. code-block:: python

        transformer = SecretTransformer(name="crm_api_key", user_profile=user_profile)
        if transformer.ready:
            print(transformer.expires_at)

    **Rules**

    - A name finds only a Secret of ``user_profile``. A ``secret_id`` or a ``secret`` is used as it is, so the caller
      must check the permission.
    - :attr:`value`, and the :attr:`manifest`'s ``spec.config.value``, are the plain text of the credential. Never log
      them.
    - Creating a transformer sends the ``secret_initializing`` signal, and ``secret_ready`` if it is :attr:`ready`.
    """

    _name: Optional[str] = None
    _api_version: str = SMARTER_API_MANIFEST_DEFAULT_VERSION
    _manifest: Optional[SAMSecret] = None
    _secret: Optional[Secret] = None
    _secret_serializer: Optional[SecretSerializer] = None
    _user_profile: Optional[UserProfile] = None

    def __init__(
        self,
        *args,
        user_profile: UserProfile,
        name: Optional[str] = None,
        api_version: Optional[str] = None,
        manifest: Optional[SAMSecret] = None,
        secret_id: Optional[int] = None,
        secret: Optional[Secret] = None,
        data: Optional[SmarterDictType] = None,
        **kwargs,
    ):
        """
        Create a transformer for the Secret that the arguments identify, of which at least one is required.

        If there is ``data``, the Secret is also saved, by :meth:`create`.

        :param args: Positional arguments, for the base class.
        :param user_profile: The owner of the Secret.
        :param name: The name of the Secret.
        :param api_version: The API version of the manifest. The default is ``smarter.sh/v1``.
        :param manifest: The manifest, as the broker validated it.
        :param secret_id: The id of an existing Secret.
        :param secret: An existing Secret, which takes precedence over ``secret_id``.
        :param data: The manifest, parsed into a dictionary.
        :param kwargs: Keyword arguments, for the base class.
        :raises SmarterSecretTransformerError: If nothing identifies the Secret, there is no user profile, no Secret
            has the id, the API version isn't supported, or ``data`` isn't a dictionary, e.g. unparsed YAML.
        :raises SAMValidationError: If the manifest isn't a Secret manifest.
        """
        # manifest and data hold the secret's unencrypted value, so only whether they were passed is logged.
        # A Pydantic model's str() doesn't use the spec's field_serializer, which masks the value.
        logger.debug(
            "called with args=%s, user_profile=%s, name=%s, api_version=%s, manifest=%s, secret_id=%s, secret=%s, data=%s, kwargs keys=%s",
            args,
            user_profile,
            name,
            api_version,
            bool(manifest),
            secret_id,
            secret,
            bool(data),
            sorted(kwargs),
        )
        super().__init__(*args, **kwargs)
        if sum([bool(name), bool(data), bool(manifest), bool(secret_id), bool(secret)]) == 0:
            raise SmarterSecretTransformerError(
                f"Must specify at least one of: name, manifest, data, secret_id, or secret. "
                f"Received name: {bool(name)} data: {bool(data)}, manifest: {bool(manifest)}, "
                f"secret_id: {bool(secret_id)}, secret: {bool(secret)}."
            )
        self._secret = secret if secret else None
        self._secret_serializer = None
        self._user_profile = user_profile

        secret_initializing.send(sender=self.__class__, secret_name=name, user_profile=user_profile)
        self._user_profile = user_profile
        if not self._user_profile:
            raise SmarterSecretTransformerError("User profile is not set.")
        if name:
            self._name = name
        if api_version:
            self._api_version = api_version

        #######################################################################
        # identifiers for existing secrets
        #######################################################################
        self._init_id(secret_id, secret)

        #######################################################################
        # Smarter API Manifest based initialization
        #######################################################################
        self._init_api_version(api_version)
        if manifest:
            self._init_manifest(manifest)

        if data:
            self._init_data(data)

        if self.ready:
            secret_ready.send(sender=self.__class__, secret=self)

    def _init_id(self, secret_id: Optional[int], secret: Optional[Secret]) -> None:
        """
        Load an existing Secret, by its id or from the Secret itself, which takes precedence.

        :param secret_id: The Secret's id, or None.
        :param secret: The Secret, or None.
        :raises SmarterSecretTransformerError: If no Secret has the id.
        """
        if secret_id:
            logger.debug(
                "Initializing secret transformer with secret_id: %s",
                secret_id,
            )
            self.id = secret_id
        if secret:
            logger.debug(
                "Initializing secret transformer with secret: %s",
                secret,
            )
            self.id = secret.id  # type: ignore[union-attr]

    def _init_api_version(self, api_version: Optional[str]) -> None:
        """
        Check the manifest's API version, and set it.

        :param api_version: The API version, or None to keep the default.
        :raises SmarterSecretTransformerError: If the API version isn't supported.
        """
        if api_version and api_version not in SMARTER_API_MANIFEST_COMPATIBILITY:
            raise SmarterSecretTransformerError(f"API version {api_version} is not compatible.")
        if api_version:
            logger.debug(
                "Initializing secret transformer with api_version: %s",
                api_version,
            )
            self._api_version = api_version

    def _init_manifest(self, manifest: SAMSecret) -> None:
        """
        Set the manifest, which a broker has already validated.

        :param manifest: The manifest.
        :raises SAMValidationError: If it isn't a
            :class:`~smarter.apps.core.secret.manifest.models.secret.model.SAMSecret`.
        """
        logger.debug(
            "Initializing secret transformer with a %s manifest",
            type(manifest).__name__,
        )
        if not isinstance(manifest, SAMSecret):
            raise SAMValidationError(f"Expected SAMSecret, but got {type(manifest)}.")
        # we received a Pydantic model from a manifest broker.
        self._manifest = manifest
        self.api_version = manifest.apiVersion

    def _init_data(self, data: SmarterDictType) -> None:
        """
        Validate a manifest that was parsed from YAML or JSON, and save the Secret.

        :param data: The manifest, as a dictionary.
        :raises SmarterSecretTransformerError: If it isn't a dictionary.
        :raises SAMValidationError: If its kind isn't ``Secret``, or its API version isn't supported.
        :raises pydantic.ValidationError: If it isn't a valid Secret manifest.
        """
        if not isinstance(data, dict):
            raise SmarterSecretTransformerError(
                f"data must be a manifest that was parsed into a dictionary, not {type(data).__name__}."
            )
        logger.debug(
            "Initializing secret transformer with data keys: %s",
            sorted(data),
        )
        self.api_version = data.get(SAMKeys.APIVERSION.value, self.api_version)
        if data.get(SAMKeys.KIND.value) != self.kind:
            raise SAMValidationError(f"Expected kind of {self.kind}, but got {data.get(SAMKeys.KIND.value)}.")
        self._manifest = SAMSecret.model_validate(data)
        self.create()

    def __str__(self) -> str:
        """Return the class name, the Secret's name and the user profile, but no value, so that it can be logged."""
        return f"{SecretTransformer.__name__}[{id(self)}](name={self.name}, user_profile={self.user_profile})"

    def __repr__(self) -> str:
        """Return the same text as :meth:`__str__`, which contains no value."""
        return self.__str__()

    ###########################################################################
    # class methods
    ###########################################################################
    # pylint: disable=W0613
    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return a small, valid Secret manifest, which the tests use.

        The example that ``smarter manifest Secret`` returns comes from the broker.

        :param kwargs: Unused.
        :returns: The manifest, as a dictionary.
        """
        return {
            SAMKeys.APIVERSION.value: SMARTER_API_MANIFEST_DEFAULT_VERSION,
            SAMKeys.KIND.value: MANIFEST_KIND,
            SAMKeys.METADATA.value: {
                SAMMetadataKeys.DESCRIPTION.value: "A secret for testing purposes",
                SAMMetadataKeys.NAME.value: "TestSecret",
                SAMMetadataKeys.TAGS.value: [],
                SAMMetadataKeys.VERSION.value: "0.1.0",
            },
            SAMKeys.SPEC.value: {
                SAMSecretSpecKeys.CONFIG.value: {
                    SAMSecretSpecKeys.VALUE.value: "test-password",
                    SAMSecretSpecKeys.EXPIRATION_DATE.value: "2026-12-31",
                }
            },
        }

    ###########################################################################
    # class instance properties
    ###########################################################################
    @property
    def api_version(self) -> str:
        """The API version of the manifest, ``smarter.sh/v1``."""
        if not self._api_version:
            self._api_version = self._manifest.apiVersion if self._manifest else SMARTER_API_MANIFEST_DEFAULT_VERSION
        return self._api_version

    @api_version.setter
    def api_version(self, value: str):
        """
        Set the API version.

        :param value: The API version.
        :raises SAMValidationError: If it isn't supported.
        """
        if value not in SMARTER_API_MANIFEST_COMPATIBILITY:
            raise SAMValidationError(
                f"Invalid api version: {value}. Must be one of: {SMARTER_API_MANIFEST_COMPATIBILITY}"
            )
        self._api_version = value

    @property
    def kind(self) -> str:
        """The kind of the manifest, ``Secret``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMSecret]:
        """
        The manifest, as a Pydantic model, or None if there is neither a manifest nor a stored Secret.

        Without a manifest, one is built from the stored Secret, including its ``status``. Its ``spec.config.value``
        is the credential in plain text. Unlike the broker's ``manifest``, the property doesn't change the Secret's
        ``last_accessed``.

        :raises SAMValidationError: If the manifest is of another kind, or the Secret has not been saved.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMSecret):
                raise SAMValidationError(f"Expected SAMSecret, but got {type(self._manifest)}.")
            return self._manifest

        if self.secret:
            # if we don't have a manifest but we do have Django ORM data then
            # we can work backwards to the Pydantic model
            metadata = SAMSecretMetadata(
                name=self.secret.name,
                description=self.secret.description,
                version=self.secret.version,
                tags=self.secret.tags_list,
                annotations=self.secret.annotations,
            )
            spec_config = SAMSecretSpecConfig(
                value=self.secret.get_secret(update_last_accessed=False) or "",
                expiration_date=self.secret.expires_at if self.secret.expires_at else None,
            )
            created_at = self.secret.created_at
            updated_at = self.secret.updated_at
            if created_at is None or updated_at is None:
                raise SAMValidationError(f"{self.kind} {self.secret.name} has not been saved, so it has no timestamps.")
            status = SAMSecretStatus(
                accountNumber=(
                    self.secret.user_profile.account.account_number
                    if self.secret.user_profile
                    and self.secret.user_profile.account
                    and self.secret.user_profile.account.account_number
                    else "missing"
                ),
                username=self.secret.user_profile.cached_user.username if self.secret.user_profile else "missing",
                recordLocator=self.secret.record_locator,
                created=created_at,
                modified=updated_at,
                last_accessed=self.secret.last_accessed,
            )
            self._manifest = SAMSecret(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=SAMSecretSpec(
                    sharing=self.secret.sharing,  # type: ignore[arg-type]
                    config=spec_config,
                ),
                status=status,
            )
        return self._manifest

    @property
    def value(self) -> Optional[str]:
        """
        The credential, in plain text, or None if it isn't available.

        It comes from the manifest, or else is decrypted from the stored Secret, without changing ``last_accessed``.
        """
        if self._manifest:
            return self._manifest.spec.config.value if self._manifest.spec and self._manifest.spec.config else None
        if self.secret:
            return self.secret.get_secret(update_last_accessed=False)
        return None

    @property
    def encrypted_value(self) -> Optional[bytes]:
        """
        The encrypted credential, or None if it isn't available.

        If there is a manifest, its value is encrypted anew each time, and the result always differs. The value of a
        stored Secret is returned as it is.
        """
        if self._manifest:
            return Secret.encrypt(value=self.value)
        if self.secret and self.secret.encrypted_value is not None:
            # a BinaryField may be read as a memoryview.
            return bytes(self.secret.encrypted_value)
        return None

    @property
    def description(self) -> Optional[str]:
        """The description, from the manifest or the stored Secret."""
        if self._manifest and self._manifest.metadata:
            return self._manifest.metadata.description
        if self.secret:
            return self.secret.description
        return None

    @property
    def version(self) -> str:
        """The version in the manifest's metadata, or ``1.0.0`` if there is none."""
        if self._manifest and self._manifest.metadata and self._manifest.metadata.version:
            return self._manifest.metadata.version
        return "1.0.0"

    @property
    def tags(self) -> set[str]:
        """The tags in the manifest's metadata, or an empty set."""
        if self._manifest and self._manifest.metadata and self._manifest.metadata.tags:
            # Convert tags (list[str]) to set for TaggableManager compatibility
            tags = self._manifest.metadata.tags
            retval = set(tags) if tags else set()

            return retval
        return set()

    @property
    def annotations(self) -> dict[str, str]:
        """The annotations in the manifest's metadata, or an empty dictionary."""
        if self._manifest and self._manifest.metadata and self._manifest.metadata.annotations:
            return self._manifest.metadata.annotations
        return {}

    @property
    def created_at(self) -> Optional[str]:
        """When the stored Secret was created, in ISO 8601 format, or None."""
        if self.secret:
            return self.secret.created_at.isoformat() if self.secret.created_at else None
        return None

    @property
    def updated_at(self) -> Optional[str]:
        """When the stored Secret was last saved, in ISO 8601 format, or None."""
        if self.secret:
            return self.secret.updated_at.isoformat() if self.secret.updated_at else None
        return None

    @property
    def last_accessed(self) -> Optional[str]:
        """
        When the credential was last read, in ISO 8601 format, or None.

        It comes from the stored Secret, or else from the manifest's ``status``.
        """
        retval = None
        if self._manifest and self._manifest.status and self._manifest.status.last_accessed:
            retval = (
                self._manifest.status.last_accessed.isoformat()
                if self._manifest.status and self._manifest.status.last_accessed
                else None
            )
        if self.secret:
            retval = self.secret.last_accessed.isoformat() if self.secret.last_accessed else None
        return retval

    @property
    def expires_at(self) -> Optional[datetime]:
        """
        When the credential expires, or None.

        It comes from the manifest, or from the stored Secret if the manifest has no ``expiration_date``. Applying a
        manifest without the field therefore keeps the stored date, and applying ``expiration_date: null`` removes it.
        """
        if self._manifest:
            config = self._manifest.spec.config
            # model_fields_set has the names of the fields that the manifest contains, whether or not they are null.
            if "expiration_date" in config.model_fields_set:
                return config.expiration_date
        if self.secret:
            return self.secret.expires_at if self.secret.expires_at else None
        return None

    @property
    def id(self) -> Optional[int]:
        """The primary key of the stored Secret, or None if it doesn't exist yet."""
        if self.secret:
            return self.secret.id  # type: ignore[return-value]
        return None

    @id.setter
    def id(self, value: int):
        """
        Load the Secret with this id from the database, whoever owns it.

        :param value: The id. 0 or None forgets the current Secret.
        :raises SmarterSecretTransformerError: If no Secret has the id.
        """

        self._name = None
        self._secret_serializer = None
        if not value:
            self._secret = None
            return

        try:
            self._secret = Secret.objects.get(pk=value)
        except Secret.DoesNotExist as e:
            raise SmarterSecretTransformerError(f"Secret.DoesNotExist: pk={value}") from e

    @property
    def secret(self) -> Optional[Secret]:
        """
        The stored Secret, or None if it doesn't exist yet.

        It is found by its name, among the Secrets of the :attr:`user_profile` only. Otherwise, :meth:`create` could
        overwrite another user's Secret of the same name, or the platform's.
        """
        if self._secret:
            return self._secret
        if not self.name:
            logger.warning("Secret name is not set.")
            return None
        if not self.user_profile:
            logger.warning("User profile is not set.")
            return None

        # Only the user_profile's own Secret. A read-permission lookup would also
        # return another account's or the platform's Secret of the same name, which
        # create() would then overwrite and describe() would reveal.
        self._secret = Secret.objects.filter(name=self.name, user_profile=self.user_profile).first()
        if self._secret:
            logger.debug(
                "initialized Django ORM Secret %s for user profile %s.",
                self._secret.name,
                self._secret.user_profile,
            )
        return self._secret

    @secret.setter
    def secret(self, value: Secret):
        """
        Set the Secret, and take the name from it, and the user profile if it has one.

        :param value: The Secret, which may be new and unsaved.
        """
        self._secret = value
        self._secret_serializer = None
        if self._secret:
            self._name = self._secret.name
            # Only set _user_profile if it exists. This will be missing on new secrets.
            if hasattr(self._secret, "user_profile") and self._secret.user_profile.id is not None:
                self._user_profile = self._secret.user_profile

    @property
    def secret_serializer(self) -> Optional[SecretSerializer]:
        """
        A serializer of the stored Secret, with every field, or None if it doesn't exist.

        Its data includes the ciphertext, so never return it to a client. See :class:`SecretSerializer`.
        """
        if self.secret and not self._secret_serializer:

            self._secret_serializer = SecretSerializer(self.secret)
        return self._secret_serializer

    def encrypted_value_to_save(self) -> Optional[bytes]:
        """
        Return the ciphertext to store for the manifest's value, which is the stored one if the value is only masked.

        ``smarter describe`` masks the credential, so a user who describes a Secret, corrects its description, and
        applies the result sends ``********word`` as the value. They want to keep the credential. The masked text says
        which one they mean, so the method compares it to the stored credential, masked in the same way.

        :returns: The ciphertext of the manifest's value, or the stored ciphertext if the value is its masked text.
        :raises SAMValidationError: If the value is masked text, but not that of the stored credential, e.g. because
            the manifest was described on another platform, or before the credential changed.
        """
        value = self.value
        if not value or not is_masked_value(value):
            return self.encrypted_value

        stored_ciphertext = self.secret.encrypted_value if self.secret and self.secret.pk else None
        if self.secret and stored_ciphertext is not None:
            stored_value = self.secret.get_secret(update_last_accessed=False)
            if stored_value and value in (stored_value, mask_string(stored_value)):
                return bytes(stored_ciphertext)

        raise SAMValidationError(
            f"The value of {self.kind} {self.name} is masked text, as smarter describe returns it, and does not match "
            "a stored credential. Replace it with the credential itself."
        )

    def manifest_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the values with which the manifest's Secret is saved, by the names of the model's fields.

        The value is encrypted. ``sharing`` is the manifest's, or else the default for the owner's account.

        :returns: The values, or None if there is no manifest.
        :raises SAMValidationError: If the manifest contains the masked text of another credential.
        """
        if not self.manifest:
            return None

        retval: SmarterDictType = {
            "id": self.id,
            "user_profile": self.user_profile,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "annotations": self.annotations,
            "last_accessed": self.last_accessed,
            "expires_at": self.expires_at,
            "encrypted_value": self.encrypted_value_to_save(),
        }
        # a manifest without sharing means the default, which is private.
        if self.user_profile is not None:
            default_sharing = Secret.default_sharing(self.user_profile)
            retval["sharing"] = self.manifest.spec.sharing or default_sharing
        return retval

    @property
    def user_profile(self) -> Optional[UserProfile]:
        """The owner of the Secret."""
        return self._user_profile

    @property
    def name(self) -> Optional[str]:
        """
        The name of the Secret, or None if it isn't known.

        It is the name with which the transformer was created, or else that of the manifest, or of the stored Secret.
        """
        if self._name:
            return self._name
        if self._manifest:
            self._name = self._manifest.metadata.name
            self._secret = None
        else:
            if self._secret:
                self._name = self._secret.name
        return self._name

    @name.setter
    def name(self, value: str):
        """
        Set the name, which must agree with that of the manifest and of the stored Secret, if there are any.

        :param value: The name. An empty one also forgets the stored Secret.
        :raises SmarterSecretTransformerError: If the manifest or the Secret has another name.
        """
        if not value:
            self._name = None
            self._secret = None
            return
        if self._manifest:
            if self._manifest.metadata.name != value:
                raise SmarterSecretTransformerError(
                    f"Cannot set name of secret to {value} when manifest is set to {self._manifest.metadata.name}."
                )
        if self._secret:
            if self._secret.name != value:
                raise SmarterSecretTransformerError(
                    f"Cannot set name of secret to {value} when secret is set to {self._secret.name}."
                )

        self._name = value

    @property
    # pylint: disable=too-many-return-statements
    def ready(self) -> bool:
        """
        Whether there is a user profile, and either a manifest or a stored Secret.

        :meth:`save`, :meth:`delete` and :meth:`to_json` do nothing until it is True.
        """

        if not self.user_profile:
            logger.warning("User profile is not set.")
            return False

        # ---------------------------------------------------------------------
        # validate whether we have either a manifest or a secret instance
        # ---------------------------------------------------------------------
        if self._manifest:
            if not self._manifest.model_validate(self._manifest.model_dump()):
                logger.warning("Pydantic model is not valid.")
                return False
            return True
        else:
            if self.secret:
                return True

        logger.warning("Not in a ready state: No manifest nor secret instance found. ")
        return False

    @property
    def data(self) -> Optional[SmarterDictType]:
        """The manifest as a dictionary, with a masked value, or None if the transformer isn't :attr:`ready`."""
        if self.ready:
            return self.to_json()
        return None

    @property
    def yaml(self) -> Optional[str]:
        """The manifest as YAML, with a masked value, or None if the transformer isn't :attr:`ready`."""
        if self.ready:
            return yaml.dump(self.to_json())
        return None

    def refresh(self) -> bool:
        """
        Load the stored Secret from the database again.

        :returns: True if the transformer is :attr:`ready` afterwards.
        """
        if self.ready:
            self.id = self.id  # type: ignore[assignment]
            return self.ready
        return False

    def yaml_to_json(self, yaml_string: str) -> SmarterDictType:
        """
        Parse a YAML string.

        :param yaml_string: The YAML.
        :returns: The data, which is a dictionary if the YAML is a manifest.
        :raises SmarterSecretTransformerError: If the string isn't valid YAML.
        """

        if self.is_valid_yaml(yaml_string):
            return yaml.safe_load(yaml_string)
        raise SmarterSecretTransformerError("Invalid data: must be a dictionary or valid YAML.")

    def is_valid_yaml(self, data) -> bool:
        """
        Return whether a string is valid YAML, which says nothing about whether it is a manifest.

        :param data: The string.
        :returns: True if it can be parsed.
        """
        try:
            yaml.safe_load(data)
            return True
        except yaml.YAMLError:
            return False

    def create(self) -> bool:
        """
        Save the manifest as a new Secret, or update the Secret if the user already has one of that name.

        The tags of a new Secret are not saved until :meth:`save` is called.

        **Side effects:** the model sends ``secret_created`` for a new Secret. For an existing one, see
        :meth:`update`.

        :returns: True if the Secret was saved, or False if there is no manifest.
        :raises SmarterSecretTransformerError: If the manifest can't be converted.
        :raises SAMValidationError: If the manifest contains the masked text of another credential.
        """

        if not self._manifest:
            logger.warning("Secret manifest is not set. Cannot create secret.")
            return False

        # self.secret, rather than self._secret, so that a Secret that exists, but
        # has not been loaded yet, is found by its name and updated rather than created again.
        if self.secret and self.secret.id:  # type: ignore[union-attr]
            self.id = self.secret.id  # type: ignore[assignment]
            logger.debug(
                "Secret %s already exists. Updating secret %s instead.",
                self.name,
                self.secret.id,  # type: ignore[union-attr]
            )
            return self.update()

        secret_data = self.manifest_to_django_orm()
        if not secret_data:
            raise SmarterSecretTransformerError(
                f"{self.formatted_class_name}.create() self.manifest_to_django_orm() returned None."
            )

        # Secret.save() sends secret_created.
        secret = Secret.objects.create(**secret_data)
        self.id = secret.id  # type: ignore[assignment]

        return True

    def update(self) -> bool:
        """
        Save the manifest's values, including the credential, to the existing Secret.

        Its id, owner and ``last_accessed`` don't change. The credential doesn't change either if the manifest has its
        masked text (:meth:`encrypted_value_to_save`).

        **Side effects:** the Secret and its tags are saved, which sends ``secret_edited``, and then
        ``secret_updated``.

        :returns: True if the Secret was saved, or False if there is no manifest or no stored Secret.
        :raises SAMValidationError: If the manifest contains the masked text of another credential.
        """

        if not self._manifest:
            logger.warning("Secret manifest is not set.")
            return False

        if not self.secret:
            logger.warning("Secret does not exist.")
            return False

        manifest_to_django_orm = self.manifest_to_django_orm()
        if not manifest_to_django_orm:
            logger.warning("Secret Django model is not set.")
            return False

        for attr, value in manifest_to_django_orm.items():
            if attr not in READ_ONLY_FIELDS:
                setattr(self._secret, attr, value)
        self.secret.save()
        self.secret.tags.set(self.tags)
        secret_updated.send(sender=self.__class__, secret=self, user_profile=self.user_profile)

        return True

    def save(self) -> bool:
        """
        Save the stored Secret with the manifest's tags, and load it again.

        **Side effects:** the model sends ``secret_edited``, and the transformer ``secret_saved``.

        :returns: True if the transformer is :attr:`ready`, or False otherwise.
        """

        if not self.ready:
            return False

        if isinstance(self.secret, Secret):
            self.secret.save()
            self.secret.tags.set(self.tags)
            self.id = self.secret.id  # type: ignore[assignment]
            secret_saved.send(sender=self.__class__, secret=self, user_profile=self.user_profile)

        return True

    def delete(self) -> bool:
        """
        Delete the stored Secret, without checking whether another resource uses it.

        The broker's ``delete`` command, which checks this, deletes the Secret itself, and doesn't call the method.

        **Side effects:** sends ``secret_deleted``.

        :returns: True if the transformer was :attr:`ready`, or False otherwise.
        """

        if not self.ready:
            return False

        secret_id = self.id
        secret_name = self.name
        if isinstance(self.secret, Secret):
            self.secret.delete()
        self._secret = None
        self._secret_serializer = None
        secret_deleted.send(sender=self.__class__, secret_id=secret_id, secret_name=secret_name)
        return True

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Return the manifest as a dictionary, with a masked value.

        :param version: The version of the format, of which there is only ``v1``.
        :returns: The manifest, or None if the transformer isn't :attr:`ready`.
        :raises SmarterSecretTransformerError: If the version is unknown.
        """
        if not self.ready:
            return None
        if not self.manifest:
            return None

        if version == "v1":
            return self.manifest.model_dump()
        raise SmarterSecretTransformerError(f"Invalid version: {version}")
