# pylint: disable=W0718
"""
The broker of API key manifests, which carries out the commands of the ``smarter`` command line on API keys.

A user can describe an API key in a manifest of the kind ``SmarterAuthToken``, and then work with it as with any other
resource: ``smarter apply`` creates or changes the key, ``smarter get`` lists the user's keys, and ``smarter delete``
deletes one. A broker is the class that carries out these commands for a kind. Between them are the manifest, which
people write, and the database row, :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, which authenticates
requests. The broker converts one into the other.

**What it provides**

- :class:`SAMSmarterAuthTokenBroker` is the broker.
- :class:`SAMSmarterAuthTokenBrokerError` is its error, which the user sees.
- :class:`SmarterAuthTokenMiniSerializer` defines the columns of ``smarter get``.
- :func:`loggable_fields` returns what the log may contain about a key.

**How it works**

For example, a user applies a manifest with the name ``website_chat`` and the username ``jdoe``:

1. The CLI's API creates the broker with the manifest, which is validated as a
   :class:`~smarter.apps.core.drf.manifest.models.auth_token.model.SAMSmarterAuthToken`.
2. :meth:`SAMSmarterAuthTokenBroker.apply` finds the user ``jdoe``, and
   :meth:`~SAMSmarterAuthTokenBroker.check_api_key_user` checks that the person who sent the request may manage that
   user's keys.
3. If ``jdoe`` has no key with this name, the key is created. Otherwise, the existing key is changed to match the
   manifest.
4. The response confirms the change, and is recorded in the Smarter Journal.

**Rules**

- The token of a new key is shown once, in the response to the ``apply`` request that created it, and only to the key's
  owner (:meth:`~SAMSmarterAuthTokenBroker.confidential_message`). It is never logged or journaled, and can't be
  recovered. An owner who didn't create the key can clone it in the web console, which shows the clone's token.
- A key is found by its owner and its name, so the command fails if an owner has two keys with the same name.
- The kind has no ``prompt`` or ``logs`` command. ``deploy`` and ``undeploy`` activate and deactivate the key.
- Never log a key's ``digest`` or ``token_key``. Log its :func:`loggable_fields` instead.
"""

import traceback
from typing import List, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from pydantic_core import ValidationError as PydanticValidationError
from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.manifest.enum import SAMSmarterAuthTokenSpecKeys
from smarter.apps.core.drf.manifest.models.auth_token.const import MANIFEST_KIND
from smarter.apps.core.drf.manifest.models.auth_token.metadata import (
    SAMSmarterAuthTokenMetadata,
)
from smarter.apps.core.drf.manifest.models.auth_token.model import SAMSmarterAuthToken
from smarter.apps.core.drf.manifest.models.auth_token.spec import (
    SAMSmarterAuthTokenSpec,
    SAMSmarterAuthTokenSpecConfig,
)
from smarter.apps.core.drf.manifest.models.auth_token.status import (
    SAMSmarterAuthTokenStatus,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.signals import broker_ready
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.common.utils import mask_email
from smarter.common.utils.decorators import camel_case
from smarter.lib import logging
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

MAX_RESULTS = 1000
logger = logging.getSmarterLogger(__name__)

#: The SmarterAuthToken fields that log messages may show. Not ``digest``, the primary key, nor
#: ``token_key``, the first characters of the token itself.
LOGGED_FIELDS = ("key_id", "name", "description", "user", "is_active", "created", "expiry", "last_used_at")


def loggable_fields(smarter_auth_token: Optional[SmarterAuthToken]) -> Optional[SmarterDictType]:
    """
    Return the fields of an API key that a log message may contain.

    :param smarter_auth_token: The API key, or None.
    :returns: The key's :data:`LOGGED_FIELDS`, as strings, or None if there is no key.
    """
    if smarter_auth_token is None:
        return None
    return {field: str(getattr(smarter_auth_token, field, None)) for field in LOGGED_FIELDS}


class SAMSmarterAuthTokenBrokerError(SAMBrokerError):
    """
    A command on an API key's manifest failed, for a reason that is specific to this kind.

    :class:`SAMSmarterAuthTokenBroker` raises it, for example if a user tries to change the API key of someone else, if
    the manifest's ``username`` doesn't exist, or if two keys of the same owner have the same name. The CLI's API
    catches it, and returns its message to the user as a journaled error response, so the message should say what the
    user can do.

    :meth:`~SAMSmarterAuthTokenBroker.apply` wraps it in a ``SAMBrokerError`` whose message contains the original one.
    """

    @property
    def get_formatted_err_message(self):
        """
        Return the text with which this broker's error messages begin.

        :returns: The prefix.
        """
        return "Smarter API SmarterAuthToken Manifest Broker Error"


class SmarterAuthTokenMiniSerializer(ModelSerializer):
    """
    Converts an API key into a row of the table that ``smarter get`` displays.

    :meth:`SAMSmarterAuthTokenBroker.get` creates one for each key, and derives the titles of the columns from its
    fields. It omits the owner, because the command lists only the user's own keys. ``key_id`` is the key's public
    identifier. Nothing of the token or its digest is included.

    The web console uses a larger one, :class:`~smarter.apps.core.drf.serializers.authtoken.SmarterAuthTokenSerializer`.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = SmarterAuthToken
        fields = ["key_id", "name", "description", "is_active", "last_used_at", "created_at", "updated_at"]


class SAMSmarterAuthTokenBroker(AbstractBroker[SmarterAuthToken, SmarterAuthToken]):
    """
    Carries out commands on one API key: it applies a manifest of the kind ``SmarterAuthToken``, or describes the key.

    The CLI's API creates a broker for each request, with the manifest, or with the name of the key if the command has
    no manifest. It then calls the method that is named after the command, and returns that method's response.

    **What each command does to an API key**

    - :meth:`apply` creates the key, or changes the existing one to match the manifest.
    - :meth:`get` lists the user's own keys, and :meth:`describe` returns the manifest of one of them.
    - :meth:`deploy` activates the key, and :meth:`undeploy` deactivates it. A deactivated key is refused, and can be
      activated again.
    - :meth:`delete` deletes the key, unless an LLMClient uses it.
    - :meth:`prompt` and :meth:`logs` aren't implemented, because an API key has neither prompts nor logs.

    **Whose key it is**

    Most resources belong to the user who applies the manifest. An API key belongs to the user whom the manifest names
    in ``spec.config.username``, who may be someone else, because an administrator can manage the keys of the account's
    users. :attr:`token_username` is that user, and :meth:`check_api_key_user` decides whether the request is allowed. A
    command that has only a name acts on a key of the user who sent it.

    **Example**

    .. code-block:: python

        broker = SAMSmarterAuthTokenBroker(request=request, name="website_chat", kind="SmarterAuthToken")
        broker.smarter_auth_token  # the API key, or None if the user has none with this name
        broker.undeploy(request)  # programs that use the key are refused from now on
    """

    # override the base abstract manifest model with the SAMSmarterAuthToken model
    _manifest: Optional[SAMSmarterAuthToken]
    _pydantic_model: Type[SAMSmarterAuthToken] = SAMSmarterAuthToken
    deployable = True
    _smarter_auth_token: Optional[SmarterAuthToken]
    _token_key: Optional[str]
    _orm_instance: Optional[SmarterAuthToken]

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker.

        The API key is looked up later, when it is first needed.

        :param args: Passed to :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Passed to :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        """
        self._smarter_auth_token = None
        self._token_key = None
        self._created = False
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can process commands, as the base class decides.

        The first time that it is ready, the ``broker_ready`` signal is sent.

        :returns: True if the broker is ready.
        """
        if not super().ready:
            return False
        self.send_broker_ready(broker_ready)
        return True

    @property
    def formatted_class_name(self) -> str:
        """
        Return the broker's dotted class name and instance id, formatted for log messages.

        :returns: The formatted name, e.g. ``smarter.apps.core.drf.manifest.brokers.auth_token.SAMSmarterAuthTokenBroker()[4401]``.
        """
        class_name = f"{__name__}.{self.__class__.__name__}()[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def smarter_auth_token(self) -> Optional[SmarterAuthToken]:
        """
        Return the API key that the broker's commands act on.

        It is looked up once, by the username of its owner and by the broker's name, and then kept. :meth:`apply` sets
        it after creating a key.

        :returns: The API key, or None if it doesn't exist or its owner isn't known.
        :raises SAMSmarterAuthTokenBrokerError: If the owner has more than one API key with the name.
        """
        if self._smarter_auth_token:
            return self._smarter_auth_token
        if isinstance(self._orm_meta_instance, SmarterAuthToken):
            # the same instance that orm_meta_instance_setter() retrieved, so that both stay in sync
            self._smarter_auth_token = self._orm_meta_instance
            return self._smarter_auth_token

        username = self.token_username
        if not username:
            logger.debug(
                "neither a manifest nor a user is set. Cannot retrieve SmarterAuthToken.",
            )
            return None

        try:
            logger.debug(
                "Retrieving SmarterAuthToken for user %s with name %s",
                mask_email(username),
                self.name,
            )
            self._smarter_auth_token = SmarterAuthToken.objects.get(user__username=username, name=self.name)
        except SmarterAuthToken.MultipleObjectsReturned:
            # the user's own data is ambiguous, which they can fix: a 400 with the message, not a 500. A broker
            # error raised from another exception is an internal error (http_status_for_exception), so the
            # MultipleObjectsReturned is not chained.
            message = self.duplicate_names_message(username)
            raise SAMSmarterAuthTokenBrokerError(  # pylint: disable=raise-missing-from
                message=message, thing=self.kind, command=SmarterJournalCliCommands.DESCRIBE
            ) from None
        except SmarterAuthToken.DoesNotExist:
            logger.debug(
                "SmarterAuthToken for user %s with name %s does not exist.",
                mask_email(username),
                self.name,
            )
            logger.debug(
                "SmarterAuthTokens: %s",
                SmarterAuthToken.objects.all(),
            )
        return self._smarter_auth_token

    @smarter_auth_token.setter
    def smarter_auth_token(self, value: Optional[SmarterAuthToken]) -> None:
        """
        Set the API key that the broker's commands act on.

        :param value: The API key, or None.
        """
        self._smarter_auth_token = value
        logger.debug(
            "set to %s",
            self._smarter_auth_token,
        )

    @property
    def token_username(self) -> Optional[str]:
        """
        Return the username of the API key's owner.

        It is the manifest's ``spec.config.username``. The commands that have only a name, such as ``describe`` and
        ``delete``, have no manifest, and act on a key of the user who sent the request.

        :returns: The username, or None if there is neither a manifest nor a user.
        """
        if self.manifest:
            return self.manifest.spec.config.username
        if isinstance(self.user, User):
            return self.user.username
        return None

    @property
    def token_key(self) -> Optional[str]:
        """
        Return the plaintext token of the API key that this broker created for its own user.

        It is a credential, so never log it.

        :returns: The token, or None if :meth:`apply` created no key, or created it for another user.
        """
        return self._token_key

    def confidential_message(self) -> Optional[str]:
        """
        Return the message with the token of a new API key, which its owner sees this once.

        An administrator who creates a key for another user doesn't get the token, with which they could act as that
        user.

        :returns: The message, or None if :attr:`token_key` is None.
        """
        if self.token_key is None:
            return None
        return f"Copy its token now, because it won't be shown again: {self.token_key}"

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to the fields of the API key's Django model.

        :returns: The fields of the manifest's ``metadata`` and ``spec.config``, with snake_case keys, and the
            ``user_profile`` of the user who sent the request.
        :raises SAMSmarterAuthTokenBrokerError: If there is no valid manifest, or its ``config`` can't be converted to a
            dict.
        """
        logger.debug("called")
        if not isinstance(self.manifest, SAMSmarterAuthToken):
            raise SAMSmarterAuthTokenBrokerError(
                f"Invalid manifest type for {self.kind} broker: {type(self.manifest)}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        metadata = super().manifest_to_django_orm()
        config_dump = self.manifest.spec.config.model_dump()
        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            raise SAMSmarterAuthTokenBrokerError(
                message=f"Invalid config dump for {self.kind} manifest: {config_dump}. Got type {type(config_dump)}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )

        retval = {
            **metadata,
            **config_dump,
        }
        logger.debug(
            "converted manifest metadata to Django ORM dict: %s",
            logging.SmarterFormattedText.json(retval),
        )
        return retval

    @camel_case()
    def django_orm_to_manifest_dict(self) -> SmarterDictType:
        """
        Convert the API key to its manifest, as a dictionary with camelCase keys.

        :returns: The manifest, with its ``status``, but without the token.
        :raises SAMSmarterAuthTokenBrokerError: If the API key doesn't exist.
        :raises SAMBrokerNotFoundError: If the manifest can't be built.
        """
        logger.debug("called")
        if not isinstance(self.smarter_auth_token, SmarterAuthToken):
            raise SAMSmarterAuthTokenBrokerError(
                f"smarter_auth_token is not a SmarterAuthToken instance: {type(self.smarter_auth_token)}",
                thing=self.kind,
                command=None,
            )
        if self.manifest is None:
            raise SAMBrokerNotFoundError(
                f"Manifest not set for {self.kind} broker. Cannot describe.",
                thing=self.thing,
                command=SmarterJournalCliCommands.DESCRIBE,
            )

        data = self.manifest.model_dump()
        return data

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def kind(self) -> str:
        """
        Return the kind of manifest that this broker handles, ``SmarterAuthToken``.

        :returns: The kind.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMSmarterAuthToken]:
        """
        Return the manifest of the API key, as a Pydantic model.

        It is built once, and then kept: from the data that the client sent, for ``apply``, or otherwise from the API
        key, if :attr:`smarter_auth_token` has already found it. If the client's data isn't valid, the error is logged.

        :returns: The manifest, or None if there is neither valid data nor an API key.
        :raises SAMSmarterAuthTokenBrokerError: If the broker was given a manifest of another kind.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMSmarterAuthToken):
                raise SAMSmarterAuthTokenBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest
        logger.debug(
            "Attempting to initialize from manifest data (%s) or smarter_auth_token %s",
            "present" if self.manifest_data is not None else "absent",
            self._smarter_auth_token,
        )
        if self.manifest_data is not None:
            try:
                logger.debug(
                    "initializing SAMSmarterAuthToken() from the manifest data",
                )
                self._manifest = SAMSmarterAuthToken.model_validate(self.manifest_sections)
                logger.debug(
                    "initialized with SAMSmarterAuthToken() from the manifest data",
                )
            except PydanticValidationError as e:
                logger.error(
                    "could not be initialized with SAMSmarterAuthToken() from the manifest data: %s",
                    str(e),
                )
        elif self._smarter_auth_token:
            status = SAMSmarterAuthTokenStatus(
                recordLocator=self._smarter_auth_token.record_locator,
                created=required(self._smarter_auth_token.created_at, "smarter_auth_token.created_at"),
                modified=required(self._smarter_auth_token.updated_at, "smarter_auth_token.updated_at"),
                lastUsedAt=self._smarter_auth_token.last_used_at,
            )
            metadata = SAMSmarterAuthTokenMetadata(
                name=str(self._smarter_auth_token.name),
                description=self._smarter_auth_token.description,
                version=self._smarter_auth_token.version,
                tags=self._smarter_auth_token.tags_list,
                annotations=self._smarter_auth_token.annotations,
            )
            spec = SAMSmarterAuthTokenSpec(
                config=SAMSmarterAuthTokenSpecConfig(
                    isActive=self._smarter_auth_token.is_active,
                    username=self._smarter_auth_token.user.username,
                    allowedNetworks=list(self._smarter_auth_token.allowed_networks or []),
                )
            )
            self._manifest = SAMSmarterAuthToken(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=spec,
                status=status,
            )
            logger.debug(
                "initialized %s from SmarterAuthToken ORM model %s: %s",
                type(self._manifest).__name__,
                self.smarter_auth_token,
                loggable_fields(self._smarter_auth_token),
            )
            return self._manifest
        else:
            # expected for commands that need no manifest, e.g. json-schema and example-manifest. A
            # command that does need one reports its absence to the client. See issue #1020.
            logger.debug(
                "%s could not be initialized: there is no manifest data or SmarterAuthToken.",
                self.kind,
            )
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """
        Return the serializer of the rows of ``smarter get``.

        :returns: :class:`SmarterAuthTokenMiniSerializer`.
        """
        return SmarterAuthTokenMiniSerializer

    ORMMetaModelClass = SmarterAuthToken
    """The Django ORM model that holds the resource's name and owner: :class:`SmarterAuthToken`."""

    @property
    def ORMModelClass(self) -> Type[SmarterAuthToken]:
        """
        Return the Django model of this broker's resource.

        :returns: :class:`~smarter.apps.core.drf.models.SmarterAuthToken`.
        """
        return SmarterAuthToken

    @property
    def orm_instance(self) -> Optional[SmarterAuthToken]:
        """
        Return the API key's database row, which the base class uses.

        It is looked up once, by the username in the manifest and the broker's name, and then kept.

        :returns: The row, or None if there is no manifest or no such key.
        :raises SAMSmarterAuthTokenBrokerError: If the owner has more than one API key with the name.
        """
        if self._orm_instance:
            return self._orm_instance
        if self.orm_meta_instance:
            self._orm_instance = self.orm_meta_instance  # type: ignore
            return self._orm_instance

        if not self.manifest:
            logger.debug(
                "manifest is not set. Cannot retrieve %s instance.",
                SmarterAuthToken.__name__,
            )
            return None
        username = self.manifest.spec.config.username
        try:
            logger.debug(
                "attempting to retrieve %s for %s owned by %s",
                SmarterAuthToken.__name__,
                self.name,
                self.user_profile,
            )
            self._orm_instance = SmarterAuthToken.objects.get(user__username=username, name=self.name)
            logger.debug(
                "retrieved %s for %s owned by %s",
                SmarterAuthToken.__name__,
                self.name,
                self.user_profile,
            )
            return self._orm_instance
        except SmarterAuthToken.MultipleObjectsReturned:
            # as in smarter_auth_token: a 400 that says which keys to rename, not a 500.
            message = self.duplicate_names_message(username)
            raise SAMSmarterAuthTokenBrokerError(  # pylint: disable=raise-missing-from
                message=message, thing=self.kind
            ) from None
        except SmarterAuthToken.DoesNotExist:
            logger.warning(
                "%s instance does not exist for %s owned by %s",
                SmarterAuthToken.__name__,
                self.name,
                self.user_profile,
            )
            return None

    def orm_meta_instance_setter(self) -> None:
        """
        Look up the row that holds the API key's name and owner, for the base class.

        An API key has no separate row for its metadata, so it is the same row as :attr:`orm_instance`. The attribute
        isn't set if the owner's username or the name isn't known, if there is no such key, or if the owner has several
        with the name. The last two are logged as warnings.
        """
        if self._orm_instance:
            logger.debug(
                "ORM instance is already set. Setting ORM meta instance to ORM instance.",
            )
            self._orm_meta_instance = self._orm_instance
            return
        username = self.token_username
        if not username:
            logger.debug(
                "neither a manifest nor a user is set. Cannot retrieve ORM meta instance for %s.",
                SmarterAuthToken.__name__,
            )
            return

        if not self.name:
            logger.debug(
                "name is not set. Cannot retrieve ORM meta instance for %s.",
                SmarterAuthToken.__name__,
            )
            return

        self._orm_meta_instance = None
        try:
            self._orm_meta_instance = SmarterAuthToken.objects.get(user__username=username, name=self.name)
            logger.debug(
                "initialized ORM meta: %s",
                loggable_fields(self.orm_meta_instance),  # type: ignore
            )
        except SmarterAuthToken.MultipleObjectsReturned:
            logger.warning(
                "%s",
                self.duplicate_names_message(mask_email(username)),
            )
        except SmarterAuthToken.DoesNotExist:
            logger.warning(
                "ORM meta does not exist for account=%s, name=%s",
                self.account_number,
                self.name,
            )
        except Exception as e:
            logger.error(
                "Error initializing ORM meta for account=%s, name=%s: %s",
                self.account_number,
                self.name,
                str(e),
            )

    def duplicate_names_message(self, username: str) -> str:
        """
        Return the error message for an owner who has more than one API key with the broker's name.

        :param username: The username of the owner.
        :returns: The message, which states how many keys have the name, and what the user can do about it.
        """
        count = SmarterAuthToken.objects.filter(user__username=username, name=self.name).count()
        message = (
            f"{count} API keys of the same user are named {self.name}. "
            "Rename all but one of them, so that the name finds a single key."
        )
        return message

    def cache_invalidations(self) -> None:
        """
        Discard the cached copy of the broker's API key, and then the base class's caches.

        :meth:`apply` calls it after it has saved the key. The key is cached under its owner's profile, which isn't that
        of the broker's user if an administrator manages another user's key.
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        if self._smarter_auth_token is not None:
            user_profile = self._smarter_auth_token.user_profile
            SmarterAuthToken.get_cached_object(invalidate=True, user_profile=user_profile, name=self.name, taggit=False)
        return super().cache_invalidations()

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example of an API key's manifest, for ``smarter manifest``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :returns: The journaled response, with the example as its data.
        """
        logger.debug("called with args: %s, kwargs: %s", args, kwargs)
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {
                SAMMetadataKeys.NAME.value: "snake-case-name",
                SAMMetadataKeys.DESCRIPTION.value: "An example Smarter API manifest for a SmarterAuthToken",
                SAMMetadataKeys.VERSION.value: "1.0.0",
            },
            SAMKeys.SPEC.value: {
                SAMSmarterAuthTokenSpecKeys.CONFIG.value: {
                    "isActive": True,
                    "username": "valid_smarter_username",
                    "allowedNetworks": ["203.0.113.0/24", "2001:db8::/32"],
                },
            },
        }
        return self.json_response_ok(command=command, data=data)

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the user's own API keys, for ``smarter get``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments: optionally a ``name``, and an annotation selector, each of which
            limits the result.
        :returns: The journaled response, with the titles of the columns and an item for each API key.
        :raises SAMSmarterAuthTokenBrokerError: If an API key can't be serialized.
        """
        logger.debug("called with args: %s, kwargs: %s", args, kwargs)
        command = SmarterJournalCliCommands(self.get.__name__)

        items: list[SmarterDictType] = []
        name = kwargs.get(SAMMetadataKeys.NAME.value)
        url = self.smarter_build_absolute_uri(request) or "Unknown URL"
        name = self.clean_cli_param(param=name, param_name="name", url=url)

        if name:
            # if the name is not None, then we are looking for a specific SmarterAuthToken
            smarter_auth_tokens = SmarterAuthToken.get_cached_objects(user=self.user, name=name)  # type: ignore
        else:
            smarter_auth_tokens = SmarterAuthToken.get_cached_objects(user=self.user)  # type: ignore
        smarter_auth_tokens = self.filter_by_annotation_selector(smarter_auth_tokens, kwargs)

        # iterate over the QuerySet and serialize each SmarterAuthToken
        for smarter_auth_token in smarter_auth_tokens:
            try:
                model_dump = SmarterAuthTokenMiniSerializer(smarter_auth_token).data
                if not model_dump:
                    raise SAMSmarterAuthTokenBrokerError(
                        f"Model dump failed for {self.kind} {smarter_auth_token.name}", thing=self.kind, command=command
                    )
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                raise SAMSmarterAuthTokenBrokerError(
                    f"Model dump failed for {self.kind} {smarter_auth_token.name}", thing=self.kind, command=command
                ) from e
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=SmarterAuthTokenMiniSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def check_api_key_user(self, api_key_user: User, command: SmarterJournalCliCommands) -> None:
        """
        Check that the broker's user may manage the API keys of another user.

        - Users manage their own keys, and a superuser manages everyone's.
        - An account's administrator (:attr:`administers_account`) also manages those of the account's other users, but
          not of a user with a higher role: a superuser, or a staff user if the administrator isn't staff.

        :param api_key_user: The owner of the API key.
        :param command: The command, for the error.
        :raises SAMSmarterAuthTokenBrokerError: If the user may not manage the owner's keys.
        """
        if self.user is None or self.user.is_superuser:
            return
        if api_key_user == self.user:
            return
        if not self.administers_account:
            raise SAMSmarterAuthTokenBrokerError(
                message="Only account admins can manage other users' API keys.",
                thing=self.kind,
                command=command,
            )
        account = self.user_profile.account if self.user_profile else None
        if not UserProfile.objects.filter(user=api_key_user, account=account).exists():
            raise SAMSmarterAuthTokenBrokerError(
                f"User {api_key_user.username} does not belong to this account.",
                thing=self.kind,
                command=command,
            )
        higher_role = api_key_user.is_superuser
        if api_key_user.is_staff and not self.user.is_staff:
            higher_role = True
        if higher_role:
            raise SAMSmarterAuthTokenBrokerError(
                f"User {self.user.username} does not have permission to create or modify API keys for users with "
                "higher administrative roles.",
                thing=self.kind,
                command=command,
            )

    def api_key_profile(self, api_key_user: User) -> Optional[UserProfile]:
        """
        Return the profile, and thereby the account, in which a new API key acts.

        It is the owner's profile in the account of the broker's user. An owner who isn't in that account, which only a
        superuser can choose, gets a key with the profile of the broker's user.

        :param api_key_user: The owner of the API key.
        :returns: The profile, or None if the broker's user has none.
        """
        if self.user_profile is None:
            return None
        own_profile = UserProfile.objects.filter(user=api_key_user, account=self.user_profile.account).first()
        return own_profile or self.user_profile

    def save_with_tags(self, smarter_auth_token: SmarterAuthToken, tags: list[str]) -> None:
        """
        Save an API key and its tags, in one transaction.

        A tag is a row that refers to the key's, so the key is saved first.

        :param smarter_auth_token: The API key.
        :param tags: The names of all of its tags, which replace the existing ones.
        """
        with transaction.atomic():
            smarter_auth_token.save()
            if self.tags_changed(smarter_auth_token, tags):
                smarter_auth_token.tags.set(tags)

    def _api_key_user(self, username: str, command: SmarterJournalCliCommands) -> User:
        """
        Return the user whom the manifest names as the API key's owner.

        :param username: The manifest's ``spec.config.username``.
        :param command: The command, for the error.
        :returns: The user.
        :raises SAMSmarterAuthTokenBrokerError: If no user has the username.
        """
        try:
            manifest_spec_config_user = User.objects.get(username=username)
        except User.DoesNotExist as e:
            raise SAMSmarterAuthTokenBrokerError(
                f"User {username} does not exist for {self.kind} {self.name}",
                thing=self.kind,
                command=command,
            ) from e
        return manifest_spec_config_user

    def _create_or_update_token(self, data: SmarterDictType, tags: list[str], api_key_user: User) -> SmarterAuthToken:
        """
        Create the API key that the manifest describes, or change and save the existing one.

        The token of a new key is kept in :attr:`token_key` if the key belongs to the broker's user, and discarded
        otherwise. It is never logged or journaled.

        :param data: The fields from the manifest, without the read-only ones and the tags.
        :param tags: The names of all of the key's tags.
        :param api_key_user: The owner of the API key.
        :returns: The saved key, which is also :attr:`smarter_auth_token`.
        """
        if self.smarter_auth_token is None:
            # The manager generates the key's digest, its primary key: without one, every key that a manifest
            # creates would be the same row.
            # The manifest's metadata always has a name, and its spec.config an isActive, so data has both.
            token, token_key = SmarterAuthToken.objects.create(
                user=api_key_user,
                user_profile=self.api_key_profile(api_key_user),
                name=data["name"],
                description=data.get("description"),
                version=data.get("version"),
                is_active=data["is_active"],
                allowed_networks=data.get("allowed_networks") or [],
                annotations=data.get("annotations"),
                tags=tags,
            )
            self.smarter_auth_token = token
            if self.user is not None and api_key_user.pk == self.user.pk:
                self._token_key = token_key
            return token
        token = self.smarter_auth_token
        # the profile in data is that of the user who sent the request. The key keeps its owner's.
        data.pop("user_profile", None)
        for key, value in data.items():
            setattr(token, key, value)
        token.user = api_key_user
        self.save_with_tags(token, tags)
        return token

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create the API key that the manifest describes, or change the existing one to match it.

        Fields that a manifest can't change, such as the ``key_id`` and the time of the last use, are ignored. The
        response doesn't contain the token of a new key: see :meth:`confidential_message`.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :returns: The journaled response, with the API version, kind and name of the key.
        :raises SAMSmarterAuthTokenBrokerError: If the broker has no user.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMBrokerError: For any other failure, for example if the owner doesn't exist, if the user may not
            manage the owner's keys (see :meth:`check_api_key_user`), or if the key can't be saved.
        """
        logger.debug("called with args: %s, kwargs: %s", args, kwargs)
        command = SmarterJournalCliCommands(self.apply.__name__)
        readonly_fields = [
            "id",
            "created_at",
            "updated_at",
            "last_used_at",
            "key_id",
            "user",
            "username",
            "digest",
            "token_key",
        ]

        if not isinstance(self.user, User):
            raise SAMSmarterAuthTokenBrokerError(
                f"Invalid user type: {type(self.user)}. User must be an instance of User.",
                thing=self.kind,
                command=command,
            )

        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not set for {self.kind} broker. Cannot apply.",
                thing=self.thing,
                command=command,
            )
        try:
            data = self.manifest_to_django_orm()
            # a tag is a row that refers to the token's, so the tags are set once the token is saved.
            tags = data.pop("tags", None) or []
            for field in readonly_fields:
                logger.debug(
                    "Removing readonly field %s from data for %s",
                    field,
                    self.kind,
                )
                data.pop(field, None)

            # handle the username
            manifest_spec_config_user = self._api_key_user(self.manifest.spec.config.username, command)

            self.check_api_key_user(manifest_spec_config_user, command)

            token = self._create_or_update_token(data, tags, manifest_spec_config_user)

            logger.debug(
                "saved %s: %s",
                token,
                loggable_fields(token),
            )
            token.refresh_from_db()
        except Exception as e:
            tb = traceback.format_exc()
            raise SAMBrokerError(message=f"Error in {command}: {e}\n{tb}", thing=self.kind, command=command) from e
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command, which an API key doesn't have.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called with args: %s, kwargs: %s", args, kwargs)
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of an API key, for ``smarter describe``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :returns: The journaled response, with the manifest as its data.
        :raises SAMSmarterAuthTokenBrokerError: If the manifest can't be built.
        :raises SAMBrokerNotFoundError: If the user has no API key with the broker's name.
        """
        logger.debug(
            "called for %s with args: %s, kwargs: %s",
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.describe.__name__)
        self._smarter_auth_token = None
        self.set_and_verify_name_param(command=command)

        if self.smarter_auth_token:
            try:
                data = self.django_orm_to_manifest_dict()
                return self.json_response_ok(command=command, data=data)
            except Exception as e:
                raise SAMSmarterAuthTokenBrokerError(
                    f"{self.kind} {self.smarter_auth_token.name} error: {str(e)}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    @classmethod
    def dependents(cls, instance: SmarterAuthToken) -> SAMDependents:
        """
        Return the resources that would break if an API key were deleted: the LLMClients that list it.

        :param instance: The API key.
        :returns: The kind ``LLMClient``, with the LLMClients that have the key in their ``spec.apiKey``.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAPIKey

        llmclients = LLMClient.objects.filter(
            id__in=LLMClientAPIKey.objects.filter(api_key=instance).values("llmclient_id")
        )
        return [(SAMKinds.LLM_CLIENT.value, llmclients)]

    @classmethod
    def references(cls, instance: SmarterAuthToken) -> SAMDependents:
        """
        Return the resources that an API key uses, of which there are none.

        :param instance: The API key.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each LLMClient that uses the API key.

        :returns: The brokers of the LLMClients that have the key in their ``spec.apiKey``.
        """
        return self.dependency_brokers_for(self.smarter_auth_token)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the API key, for ``smarter delete``.

        Programs that use it are refused at once.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :returns: The journaled response, with empty data.
        :raises SAMSmarterAuthTokenBrokerError: If the user may not manage the key (see :meth:`check_api_key_user`), or
            the key can't be deleted.
        :raises SAMBrokerDependenciesError: If an LLMClient uses the key.
        :raises SAMBrokerNotReadyError: If there is no such key.
        """
        logger.debug(
            "called for %s with args: %s, kwargs: %s",
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.delete.__name__)
        self.set_and_verify_name_param(command=command)

        if not isinstance(self.user, User):
            raise SAMSmarterAuthTokenBrokerError(
                f"Invalid user type: {type(self.user)}. User must be an instance of User.",
                thing=self.kind,
                command=command,
            )

        if self.smarter_auth_token:
            self.check_api_key_user(self.smarter_auth_token.user, command)

        self.verify_no_dependencies(command)
        if self.smarter_auth_token:
            try:
                self.smarter_auth_token.delete()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMSmarterAuthTokenBrokerError(
                    f"Failed to delete {self.kind} {self.smarter_auth_token.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} {self.name} is not ready", thing=self.kind, command=command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Activate the API key, for ``smarter deploy``.

        Nothing changes if it is already active.

        In a course's account, this deletes the student's other keys.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :returns: The journaled response, with the API version, kind and name of the key.
        :raises SAMBrokerNotReadyError: If there is no such key.
        """
        logger.debug(
            "called for %s with args: %s, kwargs: %s",
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.deploy.__name__)
        self.set_and_verify_name_param(command=command)

        if not self.smarter_auth_token:
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} is not ready", thing=self.kind, command=command)

        if not self.smarter_auth_token.is_active:
            self.smarter_auth_token.is_active = True
            self.smarter_auth_token.save()
            logger.debug(
                "Activated %s %s. Saved and refreshed from DB: %s",
                self.kind,
                self.name,
                loggable_fields(self.smarter_auth_token),
            )
        else:
            logger.debug(
                "%s %s is already active. No action taken.",
                self.kind,
                self.name,
            )

        return self.json_response_ok(command=command, data=self.command_result())

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Deactivate the API key, for ``smarter undeploy``.

        Programs that use it are refused until it is activated again.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :returns: The journaled response, with the API version, kind and name of the key.
        :raises SAMBrokerNotReadyError: If there is no such key.
        """
        logger.debug(
            "called for %s with args: %s, kwargs: %s",
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        self.set_and_verify_name_param(command=command)

        if self.smarter_auth_token:
            if self.smarter_auth_token.is_active:
                self.smarter_auth_token.is_active = False
                self.smarter_auth_token.save()
                self.smarter_auth_token.refresh_from_db()
        else:
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} is not ready", thing=self.kind, command=command)
        return self.json_response_ok(command=command, data=self.command_result())

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``logs`` command, which an API key doesn't have.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's keyword arguments, which are only logged.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called with args: %s, kwargs: %s", args, kwargs)
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(message="Logs are not implemented", thing=self.kind, command=command)
