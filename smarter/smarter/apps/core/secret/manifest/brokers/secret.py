# pylint: disable=W0718,C0302
"""
The Secret broker: how the ``smarter`` command line stores, lists, describes and deletes credentials.

An organization's applications need passwords and API keys, and a user hands them to Smarter in Secret manifests. When
the user runs a command such as ``smarter apply``, the API finds the broker of the manifest's kind, and the broker
carries it out. This module is the broker of the kind ``Secret``. What distinguishes it from the brokers of other
kinds is that the resource is confidential.

**What it provides**

- :class:`SAMSecretBroker` implements the commands.
- :class:`SAMSecretBrokerError` is the error that a client receives if one of them fails.

**How it works**

For example, a user stores the password of a sales database, as ``sales_db_password``:

1. The user runs ``smarter apply``. :attr:`~SAMSecretBroker.manifest` validates the YAML with
   :class:`~smarter.apps.core.secret.manifest.models.secret.model.SAMSecret`.
2. :meth:`~SAMSecretBroker.apply` passes the manifest to a
   :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`, which encrypts the password and
   saves it as the user's Secret.
3. The user applies a SqlConnection manifest that contains the name ``sales_db_password``.
4. ``smarter describe`` returns the Secret's manifest, with a masked value. Its ``status`` lists the SqlConnection,
   among the resources that depend on the Secret.
5. ``smarter delete`` is refused until the SqlConnection is deleted, or refers to another Secret.

**Rules**

- A user's commands affect only the user's own Secrets. The broker looks a Secret up by its name and the user's
  profile, so a colleague's Secret of the same name is never overwritten or described.
- No command returns a credential. ``get`` omits it, and ``describe`` masks it.
- The resources that use a Secret find it with :mod:`smarter.apps.core.secret.utils`, not with the broker.
"""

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
    """
    Return whether this module's logger is enabled, by the waffle switches for account and manifest logging.

    :param level: The level of the message (unused).
    :returns: True if either switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.MANIFEST_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

MAX_RESULTS = 1000


class SAMSecretBrokerError(SAMBrokerError):
    """
    Raised when a command on a Secret can't be completed, for example because the broker has no user.

    The API returns the message to the client as a journaled error response, so it must be written for the person who
    ran the command, and must never contain a credential. More specific conditions, such as a Secret that doesn't
    exist, raise a subclass of :class:`~smarter.lib.manifest.broker.SAMBrokerError` of their own.
    """

    @property
    def get_formatted_err_message(self):
        """The prefix that identifies the Secret broker in the text of its errors."""
        return "Smarter API Secret Manifest Broker Error"


class SAMSecretBroker(AbstractBroker[Secret, Secret]):
    """
    The broker of Secret manifests, with which users store the credentials that their applications need.

    A credential can be the API key of an LLM provider, the password of a database, or an access token. The broker
    saves it from a manifest, lists a user's credentials, describes one, and deletes one that is no longer used. The
    API creates one broker for each request.

    It converts between Secret manifests and the :class:`~smarter.apps.core.secret.models.Secret` model. A
    :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer` does the part that concerns the
    credential itself: finding the user's Secret, encrypting the value, and saving it.

    **Commands**

    - :meth:`apply` creates the user's Secret, or replaces its value. Any user may do so.
    - :meth:`get` lists the user's Secrets, without their values.
    - :meth:`describe` returns the manifest of one of them, with a masked value and the resources that depend on it.
    - :meth:`delete` deletes a Secret, unless a resource still uses it.
    - :meth:`example_manifest` returns a complete example.
    - :meth:`deploy`, :meth:`undeploy`, :meth:`logs` and :meth:`prompt` raise
      :class:`~smarter.lib.manifest.broker.SAMBrokerNotImplementedError`, because a Secret isn't something that runs.

    **Rules**

    The commands apply to the user's own Secrets only, even for an administrator. The web console is where an
    administrator manages the shared Secrets of others.

    The attribute ``manifest.spec.config.value`` is the credential in plain text, so never log the manifest. Return it
    to a client only through ``model_dump()``, which masks the value.
    """

    # override the base abstract manifest model with the Secret model
    _manifest: Optional[SAMSecret] = None
    _pydantic_model: Type[SAMSecret] = SAMSecret
    _secret_transformer: Optional[SecretTransformer] = None

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def secret_transformer(self) -> Optional[SecretTransformer]:
        """
        The object that finds, encrypts and saves the user's Secret, or None if there is nothing to build it from.

        It is created the first time that it is needed, from the broker's user profile and its name or manifest. It is
        None if the broker has no user profile, or has neither a name nor a manifest.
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
        """The serializer of the rows of ``get``, which has no field for the credential."""
        return SecretSerializer

    @property
    def secret(self) -> Optional[Secret]:
        """The user's stored Secret with the broker's name, or None if it doesn't exist yet."""
        if not self.secret_transformer:
            logger.warning("called with no secret_transformer")
            return None
        return self.secret_transformer.secret

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Return the manifest's ``metadata`` and ``spec.config`` as a dictionary with snake_case keys.

        :meth:`apply` doesn't use it, and neither should other code that saves a Secret. The dictionary contains the
        masked value, not the credential. :meth:`SecretTransformer.manifest_to_django_orm()
        <smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer.manifest_to_django_orm>` returns the
        fields that are saved.

        :returns: The manifest's values.
        :raises SAMSecretBrokerError: If the broker has no manifest.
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
        Return the ``status`` of a Secret's manifest: whose it is, and when it was created, saved and last read.

        :param secret: The Secret.
        :param account: The broker's account, which supplies the account number.
        :param user_profile: The broker's user profile, which supplies the username.
        :returns: The status.
        :raises ValueError: If the account has no account number, or the Secret has not been saved.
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
        Return the stored Secret as a manifest, with a masked value.

        **Side effects:** the value is decrypted in order to mask it, which updates the Secret's ``last_accessed`` and
        sends the ``secret_accessed`` signal.

        :returns: The manifest as a dictionary, or None if the Secret doesn't exist.
        :raises SAMSecretBrokerError: If the broker has no account or user profile, or the Secret can't be serialized.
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
        """The name of the class and the id of the instance, in the format that log messages use."""
        return self.formatted_text(f"{SAMSecretBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The kind of the manifests that this broker handles, ``Secret``."""
        return MANIFEST_KIND

    @property
    def name(self) -> Optional[str]:
        """
        The name of the Secret that the command is about, or None if it isn't known.

        It comes from the request or the manifest, as for every broker, or else from the stored Secret. Commands that
        concern no particular Secret, such as ``example-manifest``, need no name.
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
        The Secret manifest, as a Pydantic model, or None if there is neither a manifest nor a stored Secret.

        If the client sent a manifest, the property validates and returns it. Otherwise it builds one from the stored
        Secret, provided that :attr:`secret_transformer` already exists. In both cases, the model contains the
        credential in plain text. ``model_dump()`` masks it.

        **Side effects:** building the manifest from the stored Secret decrypts the value, which updates
        ``last_accessed``.

        :raises SAMSecretBrokerError: If the broker was given a manifest of another kind.
        :raises pydantic.ValidationError: If the client's manifest is invalid.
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
    """The Django model with the resource's name and owner, :class:`~smarter.apps.core.secret.models.Secret`."""

    @property
    def ORMModelClass(self) -> Type[Secret]:
        """The Django model that the broker saves, :class:`~smarter.apps.core.secret.models.Secret`."""
        return Secret

    @property
    def SAMModelClass(self) -> Type[SAMSecret]:
        """The Pydantic model of the manifest."""
        return SAMSecret

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a complete example of a Secret manifest, for ``smarter manifest Secret``.

        It contains a placeholder in place of a credential. Its expiration date is fixed, because the example is also
        committed as part of the API contract.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The example, in a journaled response.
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
        List the user's Secrets, for ``smarter get``.

        The rows contain no values.

        The response contains the rows, and the names and types of their columns. The CLI displays them as a table.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: The query parameters. ``name`` selects one Secret, and ``annotation`` those with matching
            annotations.
        :returns: The Secrets, in a journaled response.
        :raises SAMSecretBrokerError: If a Secret can't be serialized.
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
        Encrypt the credential in the manifest and save it, for ``smarter apply``.

        The user's Secret of that name is updated if it exists, and created otherwise. Any user may apply a Secret. It
        always becomes, or remains, the user's own.

        If the manifest has no ``expiration_date``, an existing Secret keeps its own. ``expiration_date: null`` removes
        it. If its value is the masked text
        that :meth:`describe` returns, the Secret keeps its credential. The tags are saved separately,
        because Django stores them in another table.

        **Side effects:** the Secret and its tags are saved, the signals in :mod:`smarter.apps.core.secret.signals`
        are sent, and the user's cached resources are invalidated.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The Secret's kind and name, or an error response if it can't be saved.
        :raises SAMSecretBrokerError: If the broker has no user, or no user profile.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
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
        Save the Secret that the transformer created from the manifest, and return the result of the command.

        :param secret_transformer: The transformer, which must be ready.
        :param command: The CLI command, for the journal.
        :returns: The Secret's kind and name, or an error response if it can't be saved.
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
        Refuse the command: a Secret isn't an LLM resource, so there is nothing to send a prompt to.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of one of the user's Secrets, with its status, for ``smarter describe``.

        The value is masked. If the response is applied again, the stored credential is kept.

        **Side effects:** the value is decrypted in order to mask it, which updates ``last_accessed`` and sends the
        ``secret_accessed`` signal.

        :param request: The HTTP request, whose ``name`` query parameter is the name of the Secret.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments. ``name`` is used if the request has no such parameter, and the broker's own
            name if neither is given.
        :returns: The manifest, in a journaled response.
        :raises SAMBrokerNotFoundError: If the user has no Secret of that name, or the broker has no user profile.
        :raises SAMSecretBrokerError: If the manifest can't be built.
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
        """
        Return the resources that use a Secret, and would stop working without it.

        Most refer to it with a foreign key. An ImageSearchPlugin, a FileLibraryPlugin, an LLMHost's model and an
        MCPClient's OAuth client contain its name instead. They depend on this Secret if it is the one that the name
        finds for them. A FileLibraryPlugin and an MCPClient that sign in with OAuth also have foreign keys to the
        Secrets that hold their tokens, which Smarter creates. An Extension, which isn't a SAM kind, uses the Secrets of
        its settings.

        :param instance: The Secret.
        :returns: The LLMClients, ApiConnections, SqlConnections, Databases, Providers, Proxies, LLMHosts, MCPClients,
            WebsearchPlugins, ImageSearchPlugins, FileLibraryPlugins, Vectorstores, Vectorsearches and Extensions that
            refer to the Secret, by kind.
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
            Extension,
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
            """
            Return the Secret that a plugin finds by the name of ``instance``.

            :param plugin: The plugin, whose owner determines which Secrets it may use.
            :returns: The Secret, or None if the plugin finds none.
            """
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
        token_holders = PluginDataFileLibrary.objects.filter(
            Q(oauth_access_token=instance) | Q(oauth_refresh_token=instance)
        )
        signed_in_file_libraries = PluginMeta.objects.filter(id__in=token_holders.values("plugin_id"))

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
            (
                SAMKinds.MCP_CLIENT.value,
                MCPClient.objects.filter(
                    Q(credentials=instance) | Q(oauth_refresh_token=instance) | is_oauth_client_secret
                ),
            ),
            (SAMKinds.WEBSEARCH_PLUGIN.value, plugins),
            (SAMKinds.IMAGE_SEARCH_PLUGIN.value, image_search_users),
            (SAMKinds.FILE_LIBRARY_PLUGIN.value, file_library_users),
            (SAMKinds.FILE_LIBRARY_PLUGIN.value, signed_in_file_libraries),
            (SAMKinds.VECTORSTORE.value, VectorstoreMeta.objects.filter(api_key_secret=instance)),
            (SAMKinds.VECTORSEARCH.value, Vectorsearch.objects.filter(auth_secret=instance)),
            (Extension.__name__, Extension.objects.filter(settings__secret=instance).distinct()),
        ]

    @classmethod
    def references(cls, instance: Secret) -> SAMDependents:
        """
        Return the resources that a Secret uses, of which there are none.

        :param instance: The Secret.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker, or a reference, for each resource that uses this Secret.

        :meth:`describe` reports them in the ``status``, and :meth:`delete` refuses to delete the Secret while there
        are any.

        :returns: The dependent resources, of every kind that :meth:`dependents` lists. The list is empty if the
            Secret doesn't exist.
        """
        return self.dependency_brokers_for(self.secret)

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the user's Secret, for ``smarter delete``, unless another resource uses it.

        The credential can't be restored.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: An empty result, in a journaled response.
        :raises SAMBrokerDependenciesError: If a resource, such as a Provider, still uses the Secret.
        :raises SAMBrokerNotReadyError: If the user has no Secret of that name.
        :raises SAMSecretBrokerError: If the broker has no user, or the Secret can't be deleted.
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
                self.cache_invalidations()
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
        Refuse the command: a Secret can be used as soon as it is applied, so there is nothing to deploy.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(f"{command} not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a Secret is never deployed.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(f"{command} not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a Secret doesn't run, so it has no logs.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(f"{command} not implemented", thing=self.kind, command=command)
