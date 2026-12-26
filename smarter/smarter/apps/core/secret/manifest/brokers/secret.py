# pylint: disable=W0718,C0302
"""Smarter API User Manifest handler."""

import traceback
from datetime import datetime, timezone
from typing import TYPE_CHECKING, List, Optional, Type

from django.forms.models import model_to_dict

from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_that_find,
)
from smarter.apps.core.secret.manifest.enum import (
    SAMSecretMetadataKeys,
)
from smarter.apps.core.secret.manifest.models.secret.const import MANIFEST_KIND
from smarter.apps.core.secret.manifest.models.secret.metadata import SAMSecretMetadata
from smarter.apps.core.secret.manifest.models.secret.model import SAMSecret
from smarter.apps.core.secret.manifest.models.secret.spec import (
    SAMSecretSpec,
    SAMSecretSpecConfig,
)
from smarter.apps.core.secret.manifest.models.secret.status import SAMSecretStatus
from smarter.apps.core.secret.manifest.transformers.secret import SecretTransformer
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.serializers import SecretSerializer
from smarter.apps.core.secret.utils import usable_secret
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.utils.decorators import camel_case
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType, required

if TYPE_CHECKING:
    from django.http import HttpRequest


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.MANIFEST_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

MAX_RESULTS = 1000


class SAMSecretBrokerError(SAMBrokerError):
    """Base exception for Smarter API Secret Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The heading of this error's message."""
        return "Smarter API Secret Manifest Broker Error"


class SAMSecretBroker(AbstractBroker[Secret, Secret]):
    """
    Smarter API Secret Manifest Broker.

    This class manages the lifecycle of Smarter API Secret manifests, including loading, validating, parsing, and transforming them between Django ORM models and Pydantic models for serialization and deserialization.

    **Responsibilities:**

      - Load, validate, and parse Smarter API YAML Secret manifests.
      - Initialize the corresponding Pydantic model from manifest data.
      - Interact with Django ORM models representing Secret manifests.
      - Create, update, delete, and query Secret ORM models.
      - Transform ORM models into Pydantic models for API serialization.

    **Parameters:**

      - manifest (Optional[Union[SAMSecret, str, dict]]): The manifest data, which can be a `SAMSecret` instance, a YAML/JSON string, or a dictionary.

    **Example Usage:**

      .. code-block:: python

         broker = SAMSecretBroker(manifest=manifest_data)
         manifest_model = broker.manifest
         if manifest_model:
             print(manifest_model.spec.config)

    .. note::

       The manifest can be provided as a string, dictionary, or `SAMSecret` instance. If not a `SAMSecret`, it will be loaded and validated automatically.

    .. seealso::

       - :class:`SAMSecret`
       - :class:`SAMSecretMetadata`
       - :class:`SAMSecretSpec`
       - :func:`~smarter.lib.manifest.parsing.parse_manifest`
    """

    # override the base abstract manifest model with the Secret model
    _manifest: Optional[SAMSecret] = None
    _pydantic_model: Type[SAMSecret] = SAMSecret
    _secret_transformer: Optional[SecretTransformer] = None

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    def init_secret(self):
        """Initialize the secret transformer."""
        self._manifest = None
        self._secret_transformer = None

    @property
    def secret_transformer(self) -> Optional[SecretTransformer]:
        """
        Get the `SecretTransformer` instance associated with this manifest.

        The `SecretTransformer` provides methods for creating, saving, and accessing the Django ORM `Secret` model based on the manifest data.

        :returns: SecretTransformer
            The transformer for this manifest.

        .. important::

           The `user_profile` must be set before accessing this property, or an error will be raised.

        **Example usage**::

            transformer = broker.secret_transformer
            if transformer.ready:
                transformer.save()

        .. seealso::

           :class:`SecretTransformer`
        """
        if self._secret_transformer:
            return self._secret_transformer
        if not self.user_profile:
            logger.debug("called with no user_profile")
            return None
        if self._name or self.manifest:
            self._secret_transformer = SecretTransformer(
                user_profile=self.user_profile,
                name=self._name,
                api_version=self.api_version,
                manifest=self.manifest,
            )
        return self._secret_transformer

    @property
    def SerializerClass(self) -> Type[SecretSerializer]:
        """
        Return the Django REST Framework serializer class for Smarter API Secret.

        :returns: Type[SecretSerializer]
            The serializer class.

        **Example usage**::

            broker = SAMSecretBroker(manifest=manifest_data)
            serializer_cls = broker.SerializerClass
            serializer = serializer_cls(instance=secret_instance)
        """
        return SecretSerializer

    @property
    def secret(self) -> Optional[Secret]:
        """
        Retrieve the Django ORM `Secret` model instance associated with this manifest.

        This property provides direct access to the underlying `Secret` object, allowing you to interact with its fields and methods.

        :returns: Optional[Secret]
            The corresponding Django ORM model instance, or `None` if unavailable.

        .. important::

           The returned object reflects the current state of the manifest in the database. If the manifest has not been applied or the secret does not exist, this property will return `None`.

        **Example usage**::

            secret_obj = broker.secret
            if secret_obj:
                print(secret_obj.get_secret())
                print(secret_obj.expires_at)

        .. seealso::

           :class:`Secret`
           :meth:`secret_transformer`
        """
        if not self.secret_transformer:
            logger.warning("called with no secret_transformer")
            return None
        return self.secret_transformer.secret

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the Smarter API Secret manifest into a Django ORM model dictionary.

        This method serializes the manifest's configuration data, converting camelCase keys to snake_case for compatibility with Django ORM conventions.

        :returns: dict
            A dictionary suitable for creating or updating a Django ORM `Secret` model.

        :raises SAMSecretBrokerError: if the manifest is unavailable.

        .. important::

           The returned dictionary is intended for direct use with Django ORM operations. Ensure that required fields are present before saving.

        **Example usage**::

            orm_data = broker.manifest_to_django_orm()
            if orm_data:
                secret_obj = Secret.objects.create(**orm_data)

        .. seealso::

           :class:`Secret`
           :meth:`django_orm_to_manifest_dict`
        """
        if not isinstance(self.manifest, SAMSecret):
            raise SAMSecretBrokerError(
                f"Manifest must be of type {SAMSecret.__name__} to convert to Django ORM dict, got {type(self.manifest)}: {self.manifest}",
                thing=self.kind,
            )
        metadata = super().manifest_to_django_orm()
        config_dump = self.manifest.spec.config.model_dump()
        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            config_dump = json.loads(json.dumps(config_dump))
        return {**metadata, **config_dump}

    def secret_status(self, secret: Secret, account: Account, user_profile: UserProfile) -> SAMSecretStatus:
        """
        Return the read-only ``status`` of a Secret's manifest.

        :param secret: The Secret.
        :param account: The broker's account, whose account number the status reports.
        :param user_profile: The broker's user profile, whose username the status reports.
        :returns: The status.
        :raises ValueError: if the account has no account number, or the Secret hasn't been saved.
        """
        retval = SAMSecretStatus(
            accountNumber=required(account.account_number, "account.account_number"),
            username=user_profile.user.username,
            recordLocator=secret.record_locator,
            created=required(secret.created_at, "secret.created_at"),
            modified=required(secret.updated_at, "secret.updated_at"),
            last_accessed=secret.last_accessed,
        )
        return retval

    @camel_case()
    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert a Django ORM `Secret` model instance into a Pydantic-compatible manifest dictionary.

        This method serializes the ORM model, transforms its keys to camelCase, and structures the output for use as a Smarter API Secret manifest.

        :returns: Optional[dict]
            A dictionary formatted for Pydantic model consumption, or `None` if the secret is unavailable.

        .. important::

           The returned dictionary is suitable for API responses, configuration export, or further Pydantic validation.

        .. warning::

           If the underlying secret does not exist, this method returns `None` and logs a warning.

        **Example usage**::

            manifest_dict = broker.django_orm_to_manifest_dict()
            if manifest_dict:
                print(manifest_dict["spec"]["config"]["value"])

        .. seealso::

           :class:`Secret`
           :meth:`manifest_to_django_orm`
           :class:`SAMSecret`
           :class:`SAMSecretMetadataKeys`
           :class:`SAMSecretSpecKeys`
           :class:`SAMSecretStatusKeys`
           :class:`SAMKeys`
        """
        if not self.secret:
            logger.warning("called with no secret")
            return None
        secret_dict: SmarterDictType

        if not isinstance(self.account, Account):
            raise SAMSecretBrokerError(
                message="Account not set for broker. Cannot convert to manifest dict.",
                thing=self.kind,
            )
        if not isinstance(self.user_profile, UserProfile):
            raise SAMSecretBrokerError(
                message="User profile not set for broker. Cannot convert to manifest dict.",
                thing=self.kind,
            )

        try:
            secret_dict = model_to_dict(self.secret)
            secret_dict = self.to_camel_case(secret_dict)  # type: ignore[assignment]
            secret_dict.pop("id")
        except Exception as e:
            raise SAMSecretBrokerError(
                f"Failed to serialize {self.kind} {self.secret} into camelCased Python dict",
                thing=self.kind,
                stack_trace=traceback.format_exc(),
            ) from e

        sam_secret = SAMSecret(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=SAMSecretMetadata(
                name=self.secret.name,
                description=self.secret.description,
                version=self.secret.version,
                tags=self.secret.tags_list,
                annotations=self.secret.annotations,
            ),
            spec=SAMSecretSpec(
                sharing=self.secret.sharing,  # type: ignore[arg-type]
                config=SAMSecretSpecConfig(
                    value=self.secret.get_secret() or "<- ** missing secret ** ->",
                    expiration_date=self.secret.expires_at,
                ),
            ),
            status=self.secret_status(secret=self.secret, account=self.account, user_profile=self.user_profile),
        )

        return sam_secret.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """
        Get a human-readable class name for logging and diagnostics.

        This property returns a formatted string representing the class name, which is useful for log messages and debugging output.

        :returns: str
            The formatted class name.

        **Example usage**::

            logger.debug(broker.formatted_class_name)
        """
        return self.formatted_text(f"{SAMSecretBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """
        Return the manifest kind for Smarter API Secret.

        :returns: str
            The manifest kind string.

        **Example usage**::

            broker = SAMSecretBroker(manifest=manifest_data)
            print(broker.kind)  # Output
                "Secret"
        """
        return MANIFEST_KIND

    @property
    def name(self) -> Optional[str]:
        """
        Get the name of the Smarter API Account.

        :returns: The name of the Smarter API Account, or None if not set.
        :rtype: Optional[str]
        """
        retval = super().name
        if retval:
            return retval
        if self.secret_transformer and self.secret:
            self._name = str(self.secret.name)
        if not self._name:
            # debug, not warning: commands such as json-schema and example-manifest need no name, and
            # the commands that do (get, describe, delete, ...) fail with their own error (issue #965).
            logger.debug("could not determine name, returning None")
        return self._name

    @property
    def manifest(self) -> Optional[SAMSecret]:
        """
        Return the Pydantic model representing the Smarter API Secret manifest.

        The `SAMSecret` Pydantic model is initialized with manifest data, typically the client's manifest data, parsed into a dict.
        While the top-level manifest model must be explicitly initialized, its child models are automatically cascade-initialized by Pydantic,
        with their respective data passed implicitly.

        :returns: Optional[SAMSecret]
            The initialized manifest model, or None if not available.

        .. tip::

            Use this property to access the validated manifest as a Pydantic object for further processing or serialization.

        **Example usage**::

            broker = SAMSecretBroker(manifest=manifest_data)
            manifest_model = broker.manifest
            if manifest_model:
                print(manifest_model.spec.config)

        .. seealso::

            :class:`SAMSecret`
            :class:`SAMSecretMetadata`
            :class:`SAMSecretSpec`
            :func:`~smarter.lib.manifest.parsing.parse_manifest`
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMSecret):
                raise SAMSecretBrokerError(
                    f"Manifest must be of type {SAMSecret.__name__}, got {type(self._manifest)}: {self._manifest}",
                    thing=self.kind,
                )
            return self._manifest
        logger.debug("called")
        if not self.account:
            logger.warning("called with no account")
            return None
        if not self.user_profile:
            logger.warning("called with no user_profile")
            return None
        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            self._manifest = SAMSecret.model_validate(self.manifest_sections)
            logger.debug(
                "initialized %s from manifest data",
                type(self._manifest).__name__,
            )
        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing Account model if available
        elif self._secret_transformer and self.secret:
            self._manifest = SAMSecret(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=SAMSecretMetadata(
                    name=self.secret.name,
                    description=self.secret.description,
                    version=self.secret.version,
                    tags=self.secret.tags_list,
                    annotations=self.secret.annotations,
                ),
                spec=SAMSecretSpec(
                    sharing=self.secret.sharing,  # type: ignore[arg-type]
                    config=SAMSecretSpecConfig(
                        value=self.secret.get_secret() or "<- ** missing secret ** ->",
                        expiration_date=self.secret.expires_at,
                    ),
                ),
                status=self.secret_status(secret=self.secret, account=self.account, user_profile=self.user_profile),
            )
            logger.debug(
                "initialized %s from existing Secret model",
                type(self._manifest).__name__,
            )
            return self._manifest
        if not self._manifest:
            logger.debug("could not be initialized")
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    ORMMetaModelClass = Secret
    """The Django ORM model that holds the resource's name and owner: :class:`Secret`."""

    @property
    def ORMModelClass(self) -> Type[Secret]:
        """
        Return the Django ORM model class for Smarter API Secret.

        :returns: Type[Secret]
            The Django ORM model class.

        **Example usage**::

            broker = SAMSecretBroker(manifest=manifest_data)
            model_cls = broker.ORMModelClass
            secret_instance = model_cls.objects.get(name="my_secret")
        """
        return Secret

    @property
    def SAMModelClass(self) -> Type[SAMSecret]:
        """
        Return the Pydantic model class for the broker.

        :return: The Pydantic model class definition for the broker.
        :rtype: Type[SAMSecret]
        """
        return SAMSecret

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example Smarter API Secret manifest.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :returns: SmarterJournaledJsonResponse
            A JSON response containing the example manifest.

        **Example usage**::

            response = broker.example_manifest(request)
            print(response.data)
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        current_date = datetime.now(timezone.utc)
        # fixed, because the api contract commits this example and it must be deterministic.
        expiration_date = datetime(2030, 12, 31, tzinfo=timezone.utc)
        metadata = SAMSecretMetadata(
            name="example_secret",
            description="an example secret manifest for the Smarter API Secret",
            version="1.0.0",
            tags=["example", "secret"],
            annotations={
                "smarter.sh/created-by": "smarter-admin",
                "smarter.sh/purpose": "demonstration only",
            },
        )
        config = SAMSecretSpecConfig(value="<** your unencrypted credential value **>", expiration_date=expiration_date)  # type: ignore
        spec = SAMSecretSpec(config=config)
        status = SAMSecretStatus(
            accountNumber=SMARTER_ACCOUNT_NUMBER,
            username=smarter_settings.platform_admin_username,
            recordLocator="example-record-locator",
            created=current_date,
            modified=current_date,
            last_accessed=current_date,
        )
        sam_secret = SAMSecret(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        return self.json_response_ok(command=command, data=sam_secret.model_dump())

    def get(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Retrieve Smarter API Secret manifests based on query parameters.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMSecretBrokerError:
            If there is an error during manifest retrieval or serialization.

        :returns: SmarterJournaledJsonResponse
            A JSON response containing the retrieved manifests.

        See also::

            :class:`Secret`
            :class:`smarter.apps.core.secret.serializers.SecretSerializer`
            :class:`SAMKeys`
            :class:`SCLIResponseGet`
            :class:`SCLIResponseGetData`
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.get.__name__)
        name = kwargs.get(SAMMetadataKeys.NAME.value, None)
        items: list[SmarterDictType] = []

        if name:
            secrets = Secret.objects.filter(user_profile=self.user_profile, name=name)
        else:
            secrets = Secret.objects.filter(user_profile=self.user_profile)
        secrets = self.filter_by_annotation_selector(secrets, kwargs)

        # iterate over the QuerySet and serialize each Secret. Its items must match the titles
        # from the same serializer, and must never include the secret's value.
        for secret in secrets:
            try:
                model_dump = SecretSerializer(secret).data
                if not model_dump:
                    raise SAMSecretBrokerError(
                        f"Model dump failed for {self.kind} {secret}", thing=self.kind, command=command
                    )
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                raise SAMSecretBrokerError(
                    f"Model dump failed for {self.kind} {secret}",
                    thing=self.kind,
                    command=command,
                    stack_trace=traceback.format_exc(),
                ) from e
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: self.params,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=SecretSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Apply the manifest by copying its data to the Django ORM model and saving it to the database.

        This method copies the manifest data to the corresponding Django ORM model and saves the model instance. Logging is performed to record the invocation and parameters.

        Any user may apply a Secret. The Secret is looked up by its name and the user's own profile,
        so applying creates or updates the user's own Secret, never another user's.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :returns: SmarterJournaledJsonResponse
            A JSON response indicating success or error.

        .. caution::

           Fields marked as read-only in the manifest will be removed before saving to prevent accidental overwrites.

        **Example usage**::

            response = broker.apply(request)
            if response.success:
                print("Secret applied successfully.")

        .. seealso::

           :meth:`manifest_to_django_orm`
           :meth:`django_orm_to_manifest_dict`
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.apply.__name__)

        if not isinstance(self.user, User):
            raise SAMSecretBrokerError(
                message="User not set for broker. Cannot apply manifest.",
                thing=self.kind,
                command=command,
            )

        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not set for {self.kind} broker. Cannot apply.",
                thing=self.thing,
                command=command,
            )

        if not isinstance(self.secret_transformer, SecretTransformer):
            raise SAMSecretBrokerError(
                message="Secret transformer not properly initialized. Cannot apply manifest.",
                thing=self.kind,
                command=command,
            )

        if not self.secret:
            self.secret_transformer.secret = Secret()

        try:
            self.secret_transformer.create()
        except Exception as e:
            return self.json_response_err(command=command, e=e)

        if self.secret_transformer.ready:
            return self._save_secret(self.secret_transformer, command)
        try:
            raise SAMBrokerNotReadyError(f"Secret {self.name} not ready", thing=self.kind, command=command)
        except SAMBrokerNotReadyError as err:
            return self.json_response_err(command=command, e=err)

    def _save_secret(
        self, secret_transformer: SecretTransformer, command: SmarterJournalCliCommands
    ) -> SmarterJournaledJsonResponse:
        """
        Save the Secret that the transformer created from the manifest, and answer with the command's result.

        :param secret_transformer: The ready transformer.
        :param command: The cli command.
        :returns: The command's result, or the error if the Secret can't be saved.
        """
        try:
            secret_transformer.save()
            if not isinstance(self.secret, Secret):
                raise SAMSecretBrokerError(
                    message="Secret not properly initialized after save. Manifest may not have been applied correctly.",
                    thing=self.kind,
                    command=command,
                )
            self.secret.refresh_from_db()
        except Exception as e:
            return self.json_response_err(command=command, e=e)
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            this is not implemented for Smarter API Secret manifests.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that prompt functionality is not available for this manifest type.

        :returns: SmarterJournaledJsonResponse
            This method does not return a response; it always raises an error.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Describe the Smarter API Secret manifest by retrieving its details from the database.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMSecretBrokerError:
            If there is an error during manifest retrieval or serialization.

        :returns: SmarterJournaledJsonResponse
            A JSON response containing the manifest details.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.user_profile is None:
            raise SAMBrokerNotFoundError(
                "User profile is not set. Cannot describe.",
                thing=self.kind,
                command=command,
            )
        param_name = request.GET.get("name", None)
        kwarg_name = kwargs.get(SAMSecretMetadataKeys.NAME.value, None)
        secret_name = param_name or kwarg_name or self.name
        self._name = secret_name

        self._secret_transformer = SecretTransformer(name=secret_name, user_profile=self.user_profile)
        if not isinstance(self.secret_transformer, SecretTransformer):
            raise SAMSecretBrokerError(
                message="Secret transformer not properly initialized. Cannot describe manifest.",
                thing=self.kind,
                command=command,
            )
        if not self.secret_transformer.secret:
            raise SAMBrokerNotFoundError(
                f"Failed to describe {self.kind} {secret_name} belonging to {self.user_profile}. Not found",
                thing=self.kind,
                command=command,
            )
        if not isinstance(self.manifest, SAMSecret):
            raise SAMSecretBrokerError(
                f"Manifest must be of type {SAMSecret.__name__} to describe, got {type(self.manifest)}: {self.manifest}",
                thing=self.kind,
                command=command,
            )

        if self.secret:
            try:
                data = self.manifest.model_dump()
                return self.json_response_ok(command=command, data=data)
            except Exception as e:
                raise SAMSecretBrokerError(
                    f"Failed to describe {self.kind} {self.secret}",
                    thing=self.kind,
                    command=command,
                    stack_trace=traceback.format_exc(),
                ) from e
        raise SAMBrokerNotFoundError(f"{self.kind} not ready", thing=self.kind, command=command)

    @classmethod
    def dependents(cls, instance: Secret) -> SAMDependents:
        """Return the resources that use a Secret.

        Most refer to it with a foreign key. An ImageSearchPlugin, a FileLibraryPlugin, an LLMHost's model and an
        MCPClient's OAuth client name it, and depend on it when the name finds it.

        :param instance: The Secret.
        :type instance: Secret
        :return: The LLMClients, ApiConnections, SqlConnections, Databases, Providers, Proxies, LLMHosts, MCPClients,
            WebsearchPlugins, ImageSearchPlugins, FileLibraryPlugins, Vectorstores and Vectorsearches that refer to the
            Secret.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from django.db.models import Q

        from smarter.apps.backoffice.connection.models import (
            ApiConnection,
            SqlConnection,
        )
        from smarter.apps.backoffice.llmhost.manifest.brokers.llmhost import (
            SAMLLMHostBroker,
        )
        from smarter.apps.backoffice.llmhost.models import LLMHost
        from smarter.apps.backoffice.llmtool.models import (
            PluginDataFileLibrary,
            PluginDataImageSearch,
            PluginDataWebsearch,
            PluginMeta,
        )
        from smarter.apps.backoffice.mcpclient.models import MCPClient
        from smarter.apps.backoffice.provider.models import Provider
        from smarter.apps.backoffice.proxy.models import Proxy
        from smarter.apps.backoffice.storage.models import Database
        from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
        from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        plugins = PluginMeta.objects.filter(
            id__in=PluginDataWebsearch.objects.filter(search_api_key=instance).values("plugin_id")
        )

        def secret_of(plugin: PluginMeta) -> Optional[Secret]:
            """The Secret that a plugin finds by this Secret's name."""
            return usable_secret(name, plugin.user_profile.user)

        name = instance.name or ""
        image_searches = PluginDataImageSearch.objects.filter(api_key_secret_name__iexact=name)
        file_libraries = PluginDataFileLibrary.objects.filter(
            Q(cloudfront_private_key_secret_name__iexact=name)
            | Q(oauth_client_secret_secret_name__iexact=name)
            | Q(service_account_key_secret_name__iexact=name)
        )
        image_search_plugins = PluginMeta.objects.filter(id__in=image_searches.values("plugin_id"))
        file_library_plugins = PluginMeta.objects.filter(id__in=file_libraries.values("plugin_id"))
        image_search_users = rows_that_find(image_search_plugins, instance, secret_of)
        file_library_users = rows_that_find(file_library_plugins, instance, secret_of)

        hosts_with_token = LLMHost.objects.filter(spec__model__tokenSecret__iexact=name)
        found_hosts = rows_that_find(hosts_with_token, instance, SAMLLMHostBroker.model_token_secret)
        llmhost_pks = [llmhost.pk for llmhost in found_hosts]

        # an MCPClient's OAuth client has a Secret of the MCPClient's own owner, and no other.
        is_oauth_client_secret = Q(user_profile_id=instance.user_profile_id) & (  # type: ignore[attr-defined]
            Q(oauth__config__clientSecret__iexact=name) | Q(oauth__server__clientSecret__iexact=name)
        )
        return [
            (SAMKinds.LLM_CLIENT.value, LLMClient.objects.filter(authentication_secret=instance)),
            (
                SAMKinds.API_CONNECTION.value,
                ApiConnection.objects.filter(Q(api_key=instance) | Q(proxy_password=instance)),
            ),
            (
                SAMKinds.SQL_CONNECTION.value,
                SqlConnection.objects.filter(Q(password=instance) | Q(proxy_password=instance)),
            ),
            (SAMKinds.DATABASE.value, Database.objects.filter(owner_password=instance)),
            (SAMKinds.PROVIDER.value, Provider.objects.filter(api_key=instance)),
            (SAMKinds.PROXY.value, Proxy.objects.filter(api_key_secret=instance)),
            (SAMKinds.LLM_HOST.value, LLMHost.objects.filter(Q(api_key_secret=instance) | Q(pk__in=llmhost_pks))),
            (SAMKinds.MCP_CLIENT.value, MCPClient.objects.filter(Q(credentials=instance) | is_oauth_client_secret)),
            (SAMKinds.WEBSEARCH_PLUGIN.value, plugins),
            (SAMKinds.IMAGE_SEARCH_PLUGIN.value, image_search_users),
            (SAMKinds.FILE_LIBRARY_PLUGIN.value, file_library_users),
            (SAMKinds.VECTORSTORE.value, VectorstoreMeta.objects.filter(api_key_secret=instance)),
            (SAMKinds.VECTORSEARCH.value, Vectorsearch.objects.filter(auth_secret=instance)),
        ]

    @classmethod
    def references(cls, instance: Secret) -> SAMDependents:
        """Return the resources that a Secret uses: none.

        :param instance: The Secret.
        :type instance: Secret
        :return: An empty list.
        :rtype: SAMDependents
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the resources that use this Secret.

        :return: A broker for each ApiConnection, SqlConnection, Provider, Proxy, LLMHost,
            MCPClient, WebsearchPlugin, Vectorstore and Vectorsearch that refers to this Secret.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.secret)

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Smarter API Secret manifest from the database.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMSecretBrokerError:
            If there is an error during manifest deletion.

        :returns: SmarterJournaledJsonResponse
            A JSON response indicating success or error.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.delete.__name__)

        if not isinstance(self.user, User):
            raise SAMSecretBrokerError(
                message="User not set for broker. Cannot delete manifest.",
                thing=self.kind,
                command=command,
            )

        self.verify_no_dependencies(command)
        if self.secret:
            try:
                self.secret.delete()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMSecretBrokerError(
                    f"Failed to delete {self.kind} {self.secret}",
                    thing=self.kind,
                    command=command,
                    stack_trace=traceback.format_exc(),
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    def deploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            this is not implemented for Smarter API Secret manifests.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that deploy functionality is not available for this manifest type.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(f"{command} not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            this is not implemented for Smarter API Secret manifests.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that undeploy functionality is not available for this manifest type.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(f"{command} not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            this is not implemented for Smarter API Secret manifests.

        :param request: "HttpRequest"
            The incoming HTTP request.
        :param args: tuple
            Additional positional arguments.
        :param kwargs: dict
            Additional keyword arguments.

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that logs functionality is not available for this manifest type.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(f"{command} not implemented", thing=self.kind, command=command)
