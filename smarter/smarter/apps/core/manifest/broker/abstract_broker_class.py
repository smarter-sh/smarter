# pylint: disable=C0302
"""
The abstract broker: how one kind of Smarter resource responds to the commands of the Smarter CLI.

Smarter has many kinds of resource, and one set of commands for all of them: ``smarter apply``, ``describe``, ``get``,
``delete``, ``deploy``, ``undeploy`` and ``logs``. The view that receives a command knows nothing about the resource.
It finds the broker of the resource's kind, and calls the method that is named after the command. The broker converts
between the three representations of the resource: the manifest that the client sent, the Pydantic model that validates
the manifest, and the Django ORM row that stores the resource. See ADR-024.

**What it provides**

- **The base class**: :class:`AbstractBroker`, which each kind's broker inherits. It resolves the request's user, loads
  and validates the manifest, finds the resource in the database, and builds the responses.
- **Dependencies**: :meth:`AbstractBroker.dependents` states which resources use a resource. Smarter refuses to delete
  a resource while there are any. :data:`SAMDependency` and :data:`SAMDependents` are the types involved, and
  :func:`memoized_dependencies`, :func:`dependents_exist`, :func:`rows_with_pk` and :func:`rows_that_find` help to
  implement the method.
- **A placeholder**: :class:`BrokerNotImplemented`, for a kind that has no broker.

**How it works**

For example, a user runs ``smarter apply -f guardrail.yaml``, and the CLI sends the manifest to ``/api/v1/cli/apply/``:

1. The view reads the manifest's ``kind``, and :func:`smarter.apps.core.platform.sam.registry.get_broker` returns the
   class ``SAMGuardrailBroker``.
2. The view creates the broker with the request, the user and the parsed manifest.
   :meth:`AbstractBroker.manifest_data_setter` rejects a manifest that has unknown keys, such as a misspelled one, and
   the broker's :attr:`~AbstractBroker.manifest` validates the rest with the Pydantic model.
3. The view calls the broker's ``apply()``. :meth:`AbstractBroker.manifest_to_django_orm` converts the manifest to the
   fields of the ``Guardrail`` model, and :meth:`AbstractBroker.assign_changed_fields` sets those that differ. The
   broker saves the row only if something changed.
4. :meth:`AbstractBroker.json_response_ok` returns the response, which is also recorded in the Smarter Journal with the
   resource's record locator.

Later, the user runs ``smarter delete guardrail redact_card_numbers``. The broker calls
:meth:`AbstractBroker.verify_no_dependencies` first. If an LLMClient still uses the Guardrail, the method raises
:class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerDependenciesError`, which names the LLMClient, and nothing
is deleted.

**Errors**

A broker raises a subclass of :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerError`, and the CLI's views
convert it to a response with the matching HTTP status. A command that a kind does not support raises
:class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotImplementedError`.
"""

import contextlib
import traceback
from abc import ABC, abstractmethod
from functools import wraps
from http import HTTPStatus
from typing import (
    Any,
    Callable,
    ClassVar,
    Generic,
    Iterable,
    Iterator,
    List,
    Optional,
    Tuple,
    Type,
    TypeVar,
    Union,
    cast,
)
from urllib.parse import parse_qs, urlparse

import inflect
from django.core import serializers
from django.core.handlers.asgi import ASGIRequest
from django.db import models
from django.dispatch import Signal
from django.http import HttpRequest, QueryDict
from pydantic import ValidationError
from requests import PreparedRequest
from rest_framework.request import Request
from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.caching import (
    get_cached_admin_user_for_account,
    smarter_cached_objects,
)
from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.account.models import (
    Account,
    MetaDataWithOwnershipModel,
    User,
    UserProfile,
)
from smarter.apps.core.account.signals import cache_invalidate
from smarter.apps.core.annotation.const import ANNOTATION_SELECTOR_PARAM
from smarter.apps.core.annotation.selectors import QuerySetType, filter_by_annotations
from smarter.apps.core.journal.context import journal_resource
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
    AbstractSAMOwnedSpecBase,
    client_manifest_validation,
)
from smarter.apps.core.platform.models import MetaDataModel
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.schemas import manifest_schema
from smarter.common.api import SmarterApiVersions
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.models.utils import assign_changed_fields, tags_changed
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerDependenciesError,
    SAMBrokerError,
    SAMBrokerInternalError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
    SAMBrokerPermissionError,
    SAMBrokerReadOnlyError,
)
from smarter.lib.manifest.broker.result import CliApiLogs, SAMBrokerCommandResult
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.keys import unknown_keys
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType, required

inflect_engine = inflect.engine()

SUPPORTED_API_VERSIONS = [SmarterApiVersions.V1]
SmarterRequest = Union[HttpRequest, Request, ASGIRequest]
OwnedModelT = TypeVar("OwnedModelT", bound=MetaDataModel)
"""A Django ORM model that has a name and an owner, as :meth:`AbstractBroker.get_owned_object` looks up.

E.g. a ``MetaDataWithOwnershipModel``, or a ``Budget``.
"""
ModelT = TypeVar("ModelT", bound=models.Model)
"""The Django ORM model of a broker's resource, its :attr:`AbstractBroker.ORMModelClass`."""
MetaModelT = TypeVar("MetaModelT", bound=models.Model)
"""The Django ORM model that holds a broker's resource's name and owner, its :attr:`AbstractBroker.ORMMetaModelClass`.

For most kinds it is the same model as :data:`ModelT`. A plugin's is its ``PluginMeta``.
"""

KNOWN_KINDS: frozenset[str] = frozenset(SmarterJournalThings.all())
"""Every valid broker kind.

An enum's members are fixed, so the set is built once.
"""


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Return whether this module logs, which it does while the ``MANIFEST_LOGGING`` waffle switch is on.

    :param level: The log level, which is ignored, because the switch applies to every level.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.MANIFEST_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def memoized_dependencies(func: Callable[..., List["SAMDependency"]]) -> Callable[..., List["SAMDependency"]]:
    """
    Memoize a broker's :meth:`AbstractBroker.dependencies` for the lifetime of the broker.

    Finding the dependencies takes queries, and building a broker for each takes more, so the decorated method runs at
    most once per broker. :meth:`AbstractBroker.dependency_references`, which the check before a deletion uses, bypasses
    the memoized value and always reads the current dependencies.

    .. code-block:: python

        class SAMGuardrailBroker(AbstractBroker[Guardrail, Guardrail]):

            @memoized_dependencies
            def dependencies(self) -> List[SAMDependency]:
                return self.dependency_brokers_for(self.guardrail)

    :param func: The broker's ``dependencies()`` method.
    :returns: The memoized method.
    """

    # pylint: disable=W0212
    @wraps(func)
    def wrapper(self: "AbstractBroker") -> List["SAMDependency"]:
        if self._dependencies is None:
            self._dependencies = func(self)
        return self._dependencies

    return wrapper


class SAMDependencyReference:
    """
    A resource that depends on another, identified by its kind, name and owner, without a broker.

    It takes the place of a broker in a list of dependencies in two cases:

    - :meth:`AbstractBroker.dependency_references` returns one for each dependent resource, because its callers need
      only the kind, name and owner, and building a broker is much slower.
    - :meth:`AbstractBroker.dependency_broker` returns one when the dependent resource's broker cannot be created, for
      example for a plugin whose stored model has since been removed from the list of valid models.

    In the second case the reference keeps the dependency visible. Smarter still refuses to delete the resource that is
    in use, and ``describe`` still lists the dependent resource in ``status.dependencies``.

    .. code-block:: python

        dependency = SAMDependencyReference(kind="Plugin", name="everlasting_gobstopper", user_profile=user_profile)
        print(dependency.kind, dependency.name, dependency.account)

    :param kind: The SAM kind of the resource, e.g. ``SAMKinds.STATIC_PLUGIN.value``.
    :param name: The resource's manifest name.
    :param user_profile: The resource's owner.
    """

    def __init__(self, kind: str, name: str, user_profile: Optional[UserProfile]):
        self.kind = kind
        self.name = name
        self.user_profile = user_profile

    @property
    def account(self) -> Optional[Account]:
        """The account of the resource's owner, or None if the resource has no owner."""
        return self.user_profile.account if self.user_profile else None

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(kind={self.kind}, name={self.name}, user_profile={self.user_profile})"


SAMDependency = Union["AbstractBroker", SAMDependencyReference]
"""A resource that depends on another: its broker, or a reference to it when its broker fails to initialize."""

SAMDependents = List[Tuple[Optional[str], Iterable[models.Model]]]
"""
The resources that depend on another, as their Django ORM rows, grouped by SAM kind.

Each pair is a kind, e.g. ``SAMKinds.LLM_CLIENT.value``, and the rows of that kind, usually a
lazy QuerySet. A kind of None means that each row has its own kind, in its ``kind`` field, as a
plugin's PluginMeta does. See :meth:`AbstractBroker.dependents`.
"""


def dependents_exist(rows: Iterable[models.Model]) -> bool:
    """
    Return whether there is at least one row, reading as few rows as possible.

    A QuerySet is checked with one ``EXISTS`` query. Any other iterable is read up to its first item, so a generator
    that filters rows in Python stops at the first match.

    :param rows: The rows of one kind, from :meth:`AbstractBroker.dependents`.
    :returns: True if there is a row.
    """
    if isinstance(rows, models.QuerySet):
        return rows.exists()
    return next(iter(rows), None) is not None


RowT = TypeVar("RowT", bound=models.Model)
"""A Django ORM model, as :func:`rows_with_pk` returns rows of."""


def rows_with_pk(manager: "models.Manager[RowT]", pk: Optional[int]) -> "models.QuerySet[RowT]":
    """
    Return the row that has a primary key, as a QuerySet.

    A broker's :meth:`AbstractBroker.references` uses it for a nullable foreign key, e.g. ``rows_with_pk(Secret.objects,
    llmhost.api_key_secret_id)``. Unlike a filter on the reverse relation, it also works for an unsaved instance.

    :param manager: The model's manager, e.g. ``Secret.objects``.
    :param pk: The primary key, e.g. a foreign key's id, or None.
    :returns: A QuerySet with the row, or an empty QuerySet if the key is None or there is no such row.
    """
    if pk is None:
        return manager.none()
    rows = manager.filter(pk=pk)
    return rows


def rows_that_find(
    rows: Iterable[RowT], instance: models.Model, find: Callable[[RowT], Optional[models.Model]]
) -> Iterator[RowT]:
    """
    Yield the rows whose reference by name resolves to a particular resource.

    Some manifests refer to a resource by name, without a foreign key. For example, a Catalog names the plugin that it
    is loaded from. Several accounts may have a resource of that name, so a row depends on this one only if the name
    resolves to it for the row's own owner. A broker's :meth:`AbstractBroker.dependents` uses this function for such
    references, with the same lookup that Smarter uses when it reads the resource.

    :param rows: The rows that contain the resource's name.
    :param instance: The resource, e.g. a Secret.
    :param find: A function that returns the resource to which a row's reference resolves, or None.
    :returns: An iterator over the rows that resolve to ``instance``.
    """
    for row in rows:
        found = find(row)
        if found is not None and found == instance:
            yield row


def first_arg_of_type(args: Iterable[object], types: Union[type, Tuple[type, ...]]) -> Any:
    """
    Return the first positional argument that is an instance of a type, or None.

    A broker can be passed its request, user, account, user profile and manifest
    positionally, in any order, so :class:`AbstractBroker` finds each by its type.

    :param args: The positional arguments.
    :param types: The type, or a tuple of types, as for :func:`isinstance`.
    :returns: The first argument of that type, or None if there is none.
    """
    for arg in args:
        if isinstance(arg, types):
            return arg
    return None


class AbstractBroker(ABC, SmarterRequestMixin, Generic[ModelT, MetaModelT]):
    """
    The base class of the brokers: the object that carries out the CLI's commands for one resource of one kind.

    A broker is created for each request, by the CLI API's view, for the resource that the command names. Other code
    creates one directly to work with a resource as the CLI does:

    .. code-block:: python

        broker = SAMGuardrailBroker(request, name="redact_card_numbers", kind="Guardrail", user_profile=user_profile)
        response = broker.describe(request)

    It is initialized from the first of these that is available: a manifest, the path of a manifest file, or the
    resource's name, with which it finds the row in the database.

    **Writing a broker**

    A subclass states its Django ORM models as type arguments: the model of its resource, and the model that holds the
    resource's name and owner. For most kinds the two are the same, as in ``AbstractBroker[Secret, Secret]``. A plugin's
    are different: ``AbstractBroker[PluginDataBase, PluginMeta]``. It then provides:

    - **The models**: :attr:`ORMModelClass`, :attr:`ORMMetaModelClass`, :attr:`SerializerClass` and :attr:`manifest`,
      which validates :attr:`manifest_sections` with the kind's Pydantic model.
    - **The commands**: :meth:`apply`, :meth:`describe`, :meth:`get`, :meth:`delete`, :meth:`deploy`, :meth:`undeploy`,
      :meth:`logs`, :meth:`prompt` and :meth:`example_manifest`. One that the kind does not support raises
      :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotImplementedError`. A kind that can be deployed also
      sets :attr:`deployable`.
    - **The relations to other resources**: :meth:`dependents`, :meth:`references` and :meth:`dependencies`.

    **What a subclass can use**

    - **To convert**: :meth:`manifest_to_django_orm`, :meth:`assign_changed_fields` and :meth:`tags_changed`.
    - **To authorize**: :meth:`verify_ownership`, :meth:`constrain_to_superuser` and :meth:`verify_no_dependencies`.
    - **To find resources**: :attr:`orm_instance`, :meth:`readable_by_name` and :meth:`filter_by_annotation_selector`.
    - **To respond**: :meth:`json_response_ok` and the ``json_response_err_*`` methods, which journal the response.

    A broker is true (``bool(broker)``) if it is :attr:`ready`, that is, if it has something to work with. Two brokers
    are equal if they have the same account, kind and name.
    """

    _api_version: str = SmarterApiVersions.V1
    _manifest_data: Optional[SmarterDictType] = None
    """The client's manifest, parsed into a dict, before its Pydantic model validates it."""
    _manifest: Optional[Union[AbstractSAMBase, SmarterDictType]] = None
    _pydantic_model: Type[AbstractSAMBase] = AbstractSAMBase
    _name: Optional[str] = None
    _kind: Optional[str] = None
    _validated: bool = False
    _thing: Optional[SmarterJournalThings] = None
    _broker_ready_sent: bool = False

    deployable: ClassVar[bool] = False
    """
    True when the broker implements :meth:`deploy`.

    The cli api's ``resources`` command reports it as each kind's ``Deployable``,
    and the smarter cli offers ``deploy`` and ``undeploy`` commands for those kinds.
    A broker that sets it must override :meth:`deploy`; :meth:`undeploy` may still
    raise :class:`SAMBrokerNotImplementedError`, as CustomDomain's and
    LLMHostCompute's do.
    """
    _created: bool = False
    _orm_meta_instance: Optional[MetaModelT] = None
    _orm_instance: Optional[ModelT] = None
    _journal_resource_locator: str = ""
    """The record locator of the resource that the broker acts on, kept once found: see :meth:`journal_resource_locator`."""
    _ready: bool = False
    _is_ready_abstract_broker: bool = False
    _dependencies: Optional[List[SAMDependency]] = None
    _dependency_references_only: bool = False
    """While True, :meth:`dependency_brokers` returns references instead of brokers.

    See :meth:`dependency_references`.
    """

    # pylint: disable=too-many-arguments
    def __init__(
        self,
        request: Optional[HttpRequest],
        *args,
        name: Optional[str] = None,
        kind: Optional[str] = None,
        api_version: str = SmarterApiVersions.V1,
        manifest: Optional[Union[SmarterDictType, AbstractSAMBase]] = None,
        file_path: Optional[str] = None,
        url: Optional[str] = None,
        **kwargs,
    ):
        """
        Initialize the broker from a manifest, a manifest file, or the Django ORM.

        A manifest takes precedence over a file path. With neither, the broker is initialized
        from the ORM instance named ``name`` and owned by the user profile, if there is one.

        :param request: The request, or None. It may also be passed positionally in ``args``.
        :param args: Positional arguments, among which the request, user, account, user profile
            and manifest are found by their types.
        :param name: The resource's name.
        :param kind: The resource's SAM kind, e.g. ``Guardrail``.
        :param api_version: The manifest's api version.
        :param manifest: The manifest, as a Pydantic model or as a dict, e.g. from
            :func:`~smarter.lib.manifest.parsing.parse_manifest`.
        :param file_path: The path of a manifest file, read when no manifest is passed.
        :param url: Accepted, for compatibility, but not used.
        :param kwargs: ``user``, ``account`` and ``user_profile``, and the rest, which are passed on to
            :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`.
        :raises SmarterValueError: If the kind, name or manifest is invalid.
        :raises SAMBrokerError: If the manifest's kind is not the broker's kind.
        """
        # ----------------------------------------------------------------------
        # Attempt to preset the API version, name, and kind.
        #
        # we need this in cases where no manifest is provided. if we have a
        # user_profile and name then we'll be able to build the manifest from
        # the ORM.
        # ----------------------------------------------------------------------
        self.api_version = api_version or SmarterApiVersions.V1
        if name:
            self.name_cached_property_setter(name)
        if kind:
            self.kind_setter(kind)

        # ----------------------------------------------------------------------
        # Resolve all initialization parameters to pass to the mixins.
        # ----------------------------------------------------------------------
        request, user, account, user_profile = self._resolve_init_parameters(request, args, kwargs)
        SmarterRequestMixin.__init__(
            self, request=request, *args, user=user, account=account, user_profile=user_profile, **kwargs
        )

        # ----------------------------------------------------------------------
        # Manifest resolution. A manifest takes precedence over a manifest
        # file. A manifest dict is kept as the client's manifest data, which
        # each broker's manifest property validates with its Pydantic model.
        # ----------------------------------------------------------------------
        if not manifest:
            manifest = first_arg_of_type(args, AbstractSAMBase)
        if manifest:
            self.manifest_setter(manifest)

        if not manifest and isinstance(file_path, str):
            self._init_manifest_from_file(file_path)

        # ----------------------------------------------------------------------
        # Fallback logic to initialize from the ORM, if we have a name and
        # user_profile, and we don't already have a manifest.
        # ----------------------------------------------------------------------
        if not self._manifest and self._manifest_data is None:
            self.orm_meta_instance_setter()

        self._validated = self._is_validated_after_init()

        # ----------------------------------------------------------------------
        # log initialization state.
        # ----------------------------------------------------------------------
        self.log_abstract_broker_state()

    @staticmethod
    def _resolve_init_parameters(
        request: Optional[HttpRequest],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> tuple[Optional[HttpRequest], Optional[User], Optional[Account], Optional[UserProfile]]:
        """
        Find the request, user, account and user profile that :meth:`__init__` passes to the mixins.

        Each one comes from its keyword argument, or else from the first positional argument of its type.
        ``user``, ``account`` and ``user_profile`` are removed from ``kwargs``.

        :param request: The request passed to :meth:`__init__`, or None.
        :param args: The positional arguments passed to :meth:`__init__`.
        :param kwargs: The keyword arguments passed to :meth:`__init__`, which this method changes.
        :returns: A tuple of ``(request, user, account, user_profile)``, each of which may be None.
        """
        # the request can also be a DRF Request or a PreparedRequest, which SmarterRequestMixin accepts
        # although it annotates only HttpRequest. See params.
        if not request:
            request_types = (Request, HttpRequest, ASGIRequest, PreparedRequest)
            found_request = first_arg_of_type(args, request_types)
            request = cast(Optional[HttpRequest], found_request)
        user = kwargs.pop("user", None)
        if not user:
            user = first_arg_of_type(args, User)
        account = kwargs.pop("account", None)
        if not account:
            account = first_arg_of_type(args, Account)
        user_profile = kwargs.pop("user_profile", None)
        if not user_profile:
            user_profile = first_arg_of_type(args, UserProfile)
        return request, user, account, user_profile

    def _init_manifest_from_file(self, file_path: str) -> None:
        """
        Read a manifest file into the client's manifest data, and take the broker's name from its metadata.

        :param file_path: The path of the manifest file.
        :returns: None
        """
        file_data = read_manifest_file(file_path)
        self.manifest_data_setter(file_data)
        file_metadata = self.manifest_metadata
        if file_metadata:
            self.name_cached_property_setter(file_metadata.get(SAMMetadataKeys.NAME.value))

    def _is_validated_after_init(self) -> bool:
        """
        Return whether :meth:`__init__` found something to work with.

        :returns: True if the broker has a manifest, the client's manifest data or an ORM instance.
        """
        if self._manifest:
            return True
        if self.manifest_data is not None:
            return True
        has_orm_instance = bool(self._orm_instance)
        return has_orm_instance

    def __str__(self) -> str:
        """
        Returns the string representation of the broker, naming its concrete class.

        example: ``SAMLLMClientBroker[id=140234](name=my-llmclient, user_profile=Acme-jane@acme.com)``

        :return: The string representation of the broker.
        """
        user_profile = self.user_profile or "Anonymous"
        name = self.known_name or "Unknown"

        return f"{self.__class__.__name__}[id={id(self)}](name={name}, user_profile={user_profile})"

    def __repr__(self) -> str:
        """
        Returns the developer representation of the broker, which is the same as :meth:`__str__`.

        :return: The developer representation of the broker.
        """
        return self.__str__()

    def __bool__(self) -> bool:
        """
        Return True if the broker is ready for operations.

        :return: True if the broker is ready for operations.
        """
        return self.ready

    def __hash__(self) -> int:
        """
        Return the hash of the broker based on account, kind, and name.

        :return: The hash of the broker.
        """
        return hash((self.account, self.kind, self.name))

    def __eq__(self, other: object) -> bool:
        """
        Check if two brokers are equal based on account, kind, and name.

        :param other: The other broker to compare.
        :return: True if the brokers are equal, or ``NotImplemented`` if
            ``other`` is not an :class:`AbstractBroker`.
        """
        if not isinstance(other, AbstractBroker):
            return NotImplemented
        return self.account == other.account and self.kind == other.kind and self.name == other.name

    ###########################################################################
    # Class Instance Properties
    ###########################################################################
    # a property, not SmarterHelperMixin's classproperty, so that the name has the instance's id.
    @property
    def formatted_class_name(self) -> str:  # type: ignore[override]  # pylint: disable=arguments-renamed
        """The name ``AbstractBroker`` with the instance's id, formatted for log messages."""
        return self.formatted_text(f"{__name__}.{AbstractBroker.__name__}[{id(self)}]")

    @property
    def is_ready_abstract_broker(self) -> bool:
        """
        Whether the broker has something to work with.

        The broker is ready, and stays ready, once any of these is true:

        - The request is for an example manifest.
        - The request is for a JSON schema.
        - A manifest is loaded.
        - The client's manifest data has an ``apiVersion``, ``kind``, ``metadata`` and ``spec``.
        - The ORM meta instance was found.

        Every reason that a broker is not ready is logged at DEBUG. It is normal for a command that concerns no single
        resource, such as ``get``, which returns a list. A command that does need a resource fails with
        :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotReadyError`, which the CLI's view logs.

        :returns: True if the broker is ready.
        """
        if self._is_ready_abstract_broker:
            return self._is_ready_abstract_broker

        # ---------------------------------------------------------------------
        # there are five possible ways for us to be ready.
        # ---------------------------------------------------------------------
        if self._is_example_manifest_or_json_schema_request():
            # 1.) and 2.) the request path indicates an example-manifest or a json-schema operation
            self._is_ready_abstract_broker = True
            return self._is_ready_abstract_broker
        if bool(self._manifest):
            # 3.) if we have a manifest.
            self._is_ready_abstract_broker = True
        if self.manifest_data is not None:
            # 4.) we have the client's manifest data, with all of its sections.
            self._is_ready_abstract_broker = True
        if bool(self.orm_meta_instance):
            # 5.) we have an ORM meta instance.
            self._is_ready_abstract_broker = True

        if self._is_ready_abstract_broker:
            return self._is_ready_abstract_broker

        # ---------------------------------------------------------------------
        # log every reason why we are not ready.
        # ---------------------------------------------------------------------
        self._log_why_abstract_broker_is_not_ready()

        return self._is_ready_abstract_broker

    def _is_example_manifest_or_json_schema_request(self) -> bool:
        """
        Return whether the request path is for an example manifest or a JSON schema, for :attr:`is_ready_abstract_broker`.

        :return: True if the request path contains ``example-manifest`` or ``json-schema``.
        """
        if self.request and "example-manifest" in self.request.path:
            # 1.) if the request path indicates this is an example-manifest operation
            return True
        if self.request and "json-schema" in self.request.path:
            # 2.) if the request path indicates this is a json-schema operation
            return True
        return False

    def _log_why_abstract_broker_is_not_ready(self) -> None:
        """
        Log, at DEBUG, every reason why the AbstractBroker is not ready, for :attr:`is_ready_abstract_broker`.

        :return: None
        """
        if not self._name:
            logger.debug(
                "Broker name is not set. Cannot process broker.",
            )
        if not self.srm_ready:
            logger.debug(
                "SmarterRequestMixin is not ready. Cannot process broker.",
            )
        if not bool(self._manifest):
            logger.debug(
                "returning false because manifest is not loaded.",
            )
        if self.manifest_data is None:
            logger.debug(
                "returning false because there is no manifest data.",
            )

    @property
    def abstract_broker_ready_state(self) -> str:
        """The state of :attr:`is_ready_abstract_broker`, formatted for log messages."""
        if self.is_ready_abstract_broker:
            return self.formatted_state_ready
        return self.formatted_state_not_ready

    @property
    def ready(self) -> bool:
        """
        Whether the broker can process commands.

        Both the request, as :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` resolves it, and
        :attr:`is_ready_abstract_broker` must be ready. Once true, the value is kept. Subclasses extend it with their
        own conditions.

        :returns: True if the broker is ready.
        """
        if self._ready:
            return self._ready
        retval = super().ready
        if not retval:
            logger.warning(
                "SmarterRequestMixin is not ready for kind=%s",
                self.kind,
            )
            return False
        self._ready = retval and self.is_ready_abstract_broker
        return self._ready

    @property
    def ready_state(self) -> str:
        """The state of :attr:`ready`, formatted for log messages."""
        if self.ready:
            return self.formatted_state_ready
        return self.formatted_state_not_ready

    @property
    def request(self) -> Optional[HttpRequest]:
        """The request that the broker processes, or None if it was created without one."""
        return self.smarter_request

    # a property, not SmarterRequestMixin's cached_property, because it also reads a PreparedRequest.
    @property
    def params(self) -> Optional[QueryDict]:  # type: ignore[override]
        """
        The query parameters of the request's URL.

        The request is normally a Django ``HttpRequest``. The parameters of a :class:`requests.PreparedRequest` are
        parsed from its URL, and only the first value of a repeated parameter is kept.

        :returns: The query parameters, which are empty if there is no request.
        """
        if isinstance(self.request, PreparedRequest):
            query = urlparse(self.request.url).query
            if not query:
                return QueryDict("", mutable=True)
            if isinstance(query, memoryview):
                query = query.tobytes().decode("utf-8")
            elif isinstance(query, (bytes, bytearray)):
                query = query.decode("utf-8")
            query_params = parse_qs(query)
            flat_params = {k: v[0] for k, v in query_params.items()}
            qd = QueryDict("", mutable=True)
            qd.update(flat_params)
            return qd
        if self.request:
            return self.request.GET
        return QueryDict("", mutable=True)

    @property
    def uri(self) -> Optional[str]:
        """The full URL of the request, including its query string, or None if there is no request."""
        if not self.request:
            return None

        scheme = self.request.scheme
        host = self.request.get_host()
        path = self.request.path
        params = self.request.GET.urlencode()

        url = f"{scheme}://{host}{path}"
        if params:
            url += f"?{params}"

        return url

    @property
    def created(self) -> bool:
        """
        Whether a manifest was set on the broker with :meth:`manifest_setter`.

        It says nothing about whether the resource exists in the database.

        :returns: True if the broker has a manifest that was set.
        """
        return self._created

    @property
    def is_valid(self) -> bool:
        """
        Whether the broker was initialized from something: a manifest, complete manifest data, or an ORM instance.

        :returns: True if it has any of them.
        """
        return self._validated

    @property
    def thing(self) -> SmarterJournalThings:
        """
        The broker's kind, as the Smarter Journal names it in ``SAMJournal.thing``.

        :returns: The journal's member for :attr:`kind`.
        :raises ValueError: If the broker has no kind.
        """
        if not self._thing:
            self._thing = SmarterJournalThings(self.kind)
        return self._thing

    @property
    def kind(self) -> Optional[str]:
        """The SAM kind of the broker's resource, e.g. ``Guardrail``, or None if it is not set."""
        return self._kind

    def kind_setter(self, value: Optional[str]) -> None:
        """
        Set the SAM kind of the broker's resource.

        :param value: The kind, e.g. ``Guardrail``. None is ignored, with a warning, because a kind cannot be unset.
        :raises SmarterValueError: If the value is not a string, or is not one of the kinds in ``SmarterJournalThings``.
        """
        if value is None:
            logger.warning(
                "cannot unset kind. Ignoring this operation.",
            )
            return
        if not isinstance(value, str):
            raise SmarterValueError(f"kind must be a string. Got: {type(value)} {value}")
        if value not in KNOWN_KINDS:
            raise SmarterValueError(
                f"kind '{value}' is not a valid SmarterJournalThings value. Expected one of: {SmarterJournalThings.all()}"
            )

        self._kind = value

    @property
    def name(self) -> Optional[str]:
        """
        The name of the broker's resource, which is the ``metadata.name`` of its manifest.

        Together with the user profile, the name identifies the resource in the database. It is looked up once, and then
        kept, from the first of these sources that has it:

        1. the name that the broker was created with, or that was set since;
        2. the manifest, if it is a Pydantic model;
        3. the metadata of the client's manifest data;
        4. the request's ``name`` query parameter.

        A missing name is logged at DEBUG only. Some commands, such as ``json-schema``, need no name, and those that do
        fail with an error of their own.

        :returns: The name, or None if there is none.
        """
        if self._name:
            return self._name
        if isinstance(self._manifest, AbstractSAMBase) and self._manifest.metadata and self._manifest.metadata.name:
            self._name = self._manifest.metadata.name
            return self._name
        if self._manifest_data is not None:
            metadata = self.manifest_metadata or {}
            self._name = metadata.get(SAMMetadataKeys.NAME.value)
            if self._name:
                return self._name
            logger.warning("manifest metadata does not contain a name")
        params = self.params
        if isinstance(params, QueryDict):
            name_param = params.get("name", None)
            if name_param:
                self._name = name_param
        if not self._name:
            # debug, not warning: commands such as json-schema need no name, and the commands
            # that do (get, describe, delete, ...) fail with their own error (issue #952).
            logger.debug("unable to lazily set name.")
        return self._name

    def manifest_sharing(self) -> dict[str, str]:
        """
        Return the ``sharing`` field to save for the manifest's ``spec.sharing``.

        A manifest that omits it means the default, regardless of the resource's current sharing. The default is
        private, except for the Smarter account's own resources. See
        :meth:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel.default_sharing`.

        :returns: ``{"sharing": <value>}``, or an empty dict for a kind that cannot be shared, e.g. an Account.
        """
        if not isinstance(self.manifest, AbstractSAMBase) or self.user_profile is None:
            return {}
        spec = self.manifest.spec
        if not isinstance(spec, AbstractSAMOwnedSpecBase):
            return {}
        default = MetaDataWithOwnershipModel.default_sharing(self.user_profile)
        sharing = spec.sharing or default
        return {"sharing": sharing}

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest's metadata to the fields of the resource's Django ORM model.

        The keys are converted from camelCase to snake_case. The keys of the annotations are the user's own data, so
        they are kept as they are. A subclass calls this method first, and then adds the fields of its ``spec``. The
        result is suitable for creating the row, or for :meth:`assign_changed_fields` to update it.

        :returns: The metadata's fields, the ``user_profile`` that owns the resource, and ``sharing`` if the kind has
            it.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded, or the broker has no user profile.
        :raises SAMBrokerError: If the metadata cannot be converted to a dict.
        """
        if not isinstance(self.manifest, AbstractSAMBase):
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} not found", thing=self.kind)
        if self.user_profile is None:
            raise SAMBrokerNotReadyError(
                message="No user profile set for the broker",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        metadata = self.manifest.metadata.model_dump()
        # annotation keys are user data, such as "smarter.sh/created-by", so they keep their case.
        has_annotations = "annotations" in metadata
        annotations = metadata.pop("annotations", None)
        metadata = self.to_snake_case(metadata)
        if has_annotations and isinstance(metadata, dict):
            metadata["annotations"] = annotations
        if not isinstance(metadata, dict):
            raise SAMBrokerError(
                message=f"Manifest metadata could not be converted to a dictionary. Expected a dictionary after to_snake_case transformation, but got {type(metadata)}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        retval = {
            "user_profile": self.user_profile,
            **metadata,
            **self.manifest_sharing(),
        }

        return retval

    def name_cached_property_setter(self, value: Optional[str]) -> None:
        """
        Set the broker's name, which :attr:`name` then returns.

        :attr:`name` was once a ``cached_property``, so this also deletes a cached value of it from
        the instance's ``__dict__``, if one is there.

        :param value: The name to set for the manifest, or None.
        :raises SmarterValueError: If the value is neither a string nor None.
        """
        if type(value) not in [str, type(None)]:
            raise SmarterValueError("name must be a string or None")

        self._name = value
        # Delete cached_property value if present
        try:
            del self.__dict__["name"]  # type: ignore
        except KeyError:
            pass

    @property
    def api_version(self) -> str:
        """The version of the manifest's format, e.g. ``smarter.sh/v1``."""
        return self._api_version

    @api_version.setter
    def api_version(self, value: str) -> None:
        """
        Set the version of the manifest's format.

        :param value: The version, e.g. ``smarter.sh/v1``.
        :raises SmarterValueError: If the value is not a string.
        """
        if not isinstance(value, str):
            raise SmarterValueError("api_version must be a string")
        self._api_version = value

    @property
    def manifest_data(self) -> Optional[SmarterDictType]:
        """
        The client's manifest, as a dict, if it has every section that a manifest requires.

        A broker's :attr:`manifest` validates this dict with the kind's Pydantic model. Manifest
        data that lacks an ``apiVersion``, a ``kind``, ``metadata`` or a ``spec``, or has an empty
        one, is not a manifest yet, so it is None here, and the broker is not ready.

        :returns: The manifest data, or None if there is none, or it is incomplete.
        """
        data = self._manifest_data
        if data is None:
            return None
        missing = self.missing_manifest_sections
        if missing:
            logger.debug(
                "the manifest data has no %s.",
                ", ".join(missing),
            )
            return None
        return data

    @property
    def missing_manifest_sections(self) -> list[str]:
        """
        The sections that the client's manifest data lacks, or has empty, of apiVersion, kind, metadata and spec.

        :returns: The missing sections' keys, e.g. ``["spec"]``, or an empty list if there is no
            manifest data, or it has every section.
        """
        missing: list[str] = []
        data = self._manifest_data
        if data is None:
            return missing
        for key in (SAMKeys.APIVERSION, SAMKeys.KIND, SAMKeys.METADATA, SAMKeys.SPEC):
            if not data.get(key.value):
                missing.append(key.value)
        return missing

    def manifest_data_setter(self, value: Optional[SmarterDictType]) -> None:
        """
        Set the client's manifest, as a dict.

        :param value: The manifest, as a dict, e.g. from
            :func:`~smarter.lib.manifest.parsing.parse_manifest`, or None to unset it.
        :raises SmarterValueError: If the value is not a dict.
        :raises SAMBrokerError: If the manifest's kind is not the broker's kind.
        :raises SAMValidationError: If the manifest has keys that its Pydantic model does not define.
        """
        if value is None:
            self._manifest_data = None
            return
        if not isinstance(value, dict):
            raise SmarterValueError(f"manifest data must be a dict, not a {type(value).__name__}")
        manifest_kind = value.get(SAMKeys.KIND.value)
        if manifest_kind != self.kind:
            raise SAMBrokerError(f"manifest kind '{manifest_kind}' does not match broker kind '{self.kind}'")
        self.raise_for_unknown_keys(value)
        self._manifest_data = value

    @property
    def manifest_metadata(self) -> Optional[SmarterDictType]:
        """
        The ``metadata`` of the client's manifest data.

        :returns: The metadata, or None if there is no manifest data, or it has no metadata.
        """
        if self._manifest_data is None:
            return None
        metadata = self._manifest_data.get(SAMKeys.METADATA.value)
        if not isinstance(metadata, dict):
            return None
        return metadata

    @property
    def manifest_status(self) -> Optional[SmarterDictType]:
        """
        The ``status`` of the client's manifest data.

        :returns: The status, or None if there is no manifest data, or it has no status.
        """
        if self._manifest_data is None:
            return None
        status = self._manifest_data.get(SAMKeys.STATUS.value)
        return status

    @property
    def manifest_sections(self) -> SmarterDictType:
        """
        The apiVersion, kind, metadata and spec of the client's manifest data, to validate a SAM model with.

        A broker builds its manifest with, e.g., ``SAMGuardrail.model_validate(self.manifest_sections)``.
        The client's ``status`` is left out, because it is read-only. A section that the manifest data
        doesn't have is None, which the model's validation rejects. Each call returns a new dict, which
        a broker may add the status to.

        :returns: A dict with the keys ``apiVersion``, ``kind``, ``metadata`` and ``spec``.
        """
        data = self._manifest_data or {}
        sections: SmarterDictType = {}
        for key in (SAMKeys.APIVERSION, SAMKeys.KIND, SAMKeys.METADATA, SAMKeys.SPEC):
            sections[key.value] = data.get(key.value)
        return sections

    def raise_for_unknown_keys(self, manifest: object) -> None:
        """
        Raise a validation error if the manifest has keys that its Pydantic model does not define.

        The models ignore such keys, so that a misspelled key, e.g. ``defaultTemperatura``, would
        otherwise be silently ignored, rather than be reported to the client as an error.

        :param manifest: The manifest, as a dict. Anything else is not checked, nor is a manifest of a
            broker whose Pydantic model is :class:`~smarter.apps.core.manifest.models.AbstractSAMBase` itself.
        :raises SAMValidationError: If the manifest has keys that its Pydantic model does not define.
        """
        if not isinstance(manifest, dict):
            return
        model = self._pydantic_model
        if not issubclass(model, AbstractSAMBase):
            return
        if model is AbstractSAMBase:
            return
        unknown = unknown_keys(model, manifest)
        if unknown:
            raise SAMValidationError(
                f"The {self.kind} manifest has keys that it does not define: {', '.join(unknown)}. "
                "Check their spelling, or remove them."
            )

    ###########################################################################
    # Abstract Properties
    ###########################################################################
    @property
    @abstractmethod
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The Django REST Framework serializer of the resource, with which ``get`` lists the resources."""
        raise SAMBrokerNotImplementedError(message="", thing=self.thing, command=None)

    ORMMetaModelClass: ClassVar[Type[models.Model]]
    """
    The Django ORM model that holds the resource's name and owner, set by each broker class, e.g. ``Guardrail``.

    For most kinds it is the same model as :attr:`ORMModelClass`; a plugin's is its ``PluginMeta``. It is a class
    attribute, rather than a property, so that code can read it from the broker class without building a broker:
    :meth:`smarter.apps.backoffice.api.v1.cli.brokers.Brokers.owned_models` reads every kind's from the registry.
    """

    @property
    @abstractmethod
    def ORMModelClass(self) -> Type[ModelT]:
        """The Django ORM model of the broker's resource, e.g. ``Guardrail``."""
        raise SAMBrokerNotImplementedError(
            message="Subclasses must implement the ModelClass", thing=self.thing, command=None
        )

    @property
    def orm_meta_instance(self) -> Optional[MetaModelT]:
        """
        The Django ORM row that holds the resource's name and owner, or None if it was not found.

        :meth:`orm_meta_instance_setter` finds it, by the broker's name and user profile. For most kinds it is the same
        row as :attr:`orm_instance`. The two differ for a kind that keeps its name and owner in a parent model, such as
        a plugin, whose meta instance is its ``PluginMeta``.
        """
        return self._orm_meta_instance

    def orm_meta_instance_setter(self) -> None:
        """
        Find the row that holds the resource's name and owner, and keep it for :attr:`orm_meta_instance`.

        The row is looked up in :attr:`ORMMetaModelClass` by name, for each owner in the order of
        :meth:`owner_user_profiles`. If that model is also :attr:`ORMModelClass` and the ORM instance is already known,
        the instance is used without a query. If the broker has no name or user profile, the method does nothing.
        Without a match, :attr:`orm_meta_instance` is None.

        :raises SAMBrokerNotImplementedError: If the model does not inherit from ``MetaDataModel``, in which case the
            subclass must override this method.
        """
        if not self._name or not self._user_profile:
            return
        orm_instance = self._orm_instance
        same_model_class = self.ORMMetaModelClass == self.ORMModelClass
        if same_model_class and isinstance(orm_instance, self.ORMMetaModelClass):
            # ORMMetaModelClass is a class attribute, which can't name the class's MetaModelT, so a type checker
            # can't tell that an instance of it is one. Each broker class sets it to its MetaModelT.
            self._orm_meta_instance = cast(MetaModelT, orm_instance)
            return

        meta_model_class = self.ORMMetaModelClass
        if not issubclass(meta_model_class, MetaDataModel):
            raise SAMBrokerNotImplementedError(
                message=f"{meta_model_class.__name__} is not a MetaDataModel, so {self.__class__.__name__} must override orm_meta_instance_setter()",
                thing=self.thing,
                command=None,
            )
        meta_instance = self.get_owned_object(meta_model_class, "orm_meta_instance_setter")
        # an instance of ORMMetaModelClass, which each broker class sets to its MetaModelT. See above.
        self._orm_meta_instance = cast(Optional[MetaModelT], meta_instance)

    def owner_user_profiles(self) -> Iterator[Optional[UserProfile]]:
        """
        Yield the user profiles that may own the broker's resource, in the order in which to try them.

        They are the broker's user profile, that of the account's administrator, and that of the Smarter administrator.
        Each is looked up only if the resource does not belong to the one before it.

        :returns: An iterator over the user profiles.
        """
        yield self.user_profile
        account_admin_user = get_cached_admin_user_for_account(account=self.account)  # type: ignore
        account_admin_user_profile = UserProfile.get_cached_object(user=account_admin_user)  # type: ignore
        yield account_admin_user_profile
        yield smarter_cached_objects.smarter_admin_user_profile

    def get_owned_object(self, model_class: Type[OwnedModelT], caller: str) -> Optional[OwnedModelT]:
        """
        Return the row that has the broker's name, from the first owner that has one.

        The owners are tried in the order of :meth:`owner_user_profiles`. A row of another owner that the user may not
        see, such as a private one, is skipped. Finding no row is expected, for example when a manifest is applied for
        the first time. Several rows for one owner, or an unexpected error, are logged as errors, and end the search.

        :param model_class: The model in which to look up the row.
        :param caller: The calling method's name, for log messages.
        :returns: The row, or None if there is none or the search failed.
        """
        for user_profile in self.owner_user_profiles():
            try:
                owned_object = model_class.get_cached_object(name=self.name, user_profile=user_profile)
                is_own = user_profile == self.user_profile
                if not is_own and isinstance(owned_object, MetaDataWithOwnershipModel):
                    if not owned_object.is_visible_to(self.user):
                        continue
                # get_cached_object() is annotated as returning models.Model, but returns a row of
                # the class it is called on.
                return cast(OwnedModelT, owned_object)
            except model_class.MultipleObjectsReturned:
                logger.error(
                    ".%s() - Multiple %s instances found for name '%s' and user_profile '%s'. Cannot determine which one to use.",
                    caller,
                    model_class.__name__,
                    self.name,
                    user_profile,
                )
                return None
            except model_class.DoesNotExist:
                continue
            # pylint: disable=broad-except
            except Exception as e:
                logger.error(
                    ".%s() - unexpected error retrieving %s for %s owned by %s: %s",
                    caller,
                    model_class.__name__,
                    self.name,
                    user_profile,
                    e,
                    exc_info=True,
                )
                return None
        return None

    @property
    def orm_instance(self) -> Optional[ModelT]:
        """
        The Django ORM row of the broker's resource, or None if the resource does not exist.

        The row is looked up once, and then kept. If :attr:`orm_meta_instance` is a row of the same model, it is used.
        Otherwise the row is looked up by the broker's name, for each owner in the order of :meth:`owner_user_profiles`:
        the user, the account's administrator, and the Smarter administrator. A broker without a name or a user profile
        has no row.

        :returns: The row, or None.
        :raises SAMBrokerNotImplementedError: If the model does not inherit from ``MetaDataModel``, in which case the
            subclass must override this property.
        """
        if self._orm_instance:
            return self._orm_instance

        # this should work in any cases where orm_instance() is not overridden
        # by a subclass. The meta instance is the ORM instance only when both
        # are of the same model, e.g. not a plugin's PluginMeta.
        orm_meta_instance = self.orm_meta_instance
        if isinstance(orm_meta_instance, self.ORMModelClass):
            self._orm_instance = orm_meta_instance
            return self._orm_instance

        if not self.name:
            return None
        if not self.user_profile:
            return None

        model_class = self.ORMModelClass
        if not issubclass(model_class, MetaDataModel):
            raise SAMBrokerNotImplementedError(
                message=f"{model_class.__name__} is not a MetaDataModel, so {self.__class__.__name__} must override orm_instance",
                thing=self.thing,
                command=None,
            )
        orm_instance = self.get_owned_object(model_class, "orm_instance")
        self._orm_instance = orm_instance
        if orm_instance is None:
            return None
        if isinstance(orm_instance, self.ORMMetaModelClass):
            # an instance of ORMMetaModelClass, which each broker class sets to its MetaModelT. See
            # orm_meta_instance_setter().
            self._orm_meta_instance = cast(MetaModelT, orm_instance)
        else:
            self.orm_meta_instance_setter()

        return self._orm_instance

    @property
    def SAMModelClass(self) -> Type[AbstractSAMBase]:
        """The Pydantic model that validates the kind's manifests."""
        return self._pydantic_model

    @property
    @abstractmethod
    def manifest(self) -> Optional[Union[AbstractSAMBase, SmarterDictType]]:
        """
        The resource's manifest, as the kind's Pydantic model.

        A subclass builds it on first access, from :attr:`manifest_sections` if the client sent a manifest, or else from
        the ORM row.

        :returns: The manifest, or None if there is neither.
        """
        raise SAMBrokerNotImplementedError("Subclasses must implement the manifest property.")

    def manifest_setter(self, value: Optional[Union[AbstractSAMBase, SmarterDictType]]) -> None:
        """
        Set the broker's manifest.

        A Pydantic model also sets the broker's API version, name and kind. A dict becomes the client's manifest data,
        and is validated with the Pydantic model immediately, so that an invalid manifest fails here, as the client's
        error.

        :param value: The manifest, as a Pydantic model or a dict, or None to unset it.
        :raises SmarterValueError: If a dict lacks a section, or has another ``apiVersion`` than the broker.
        :raises SAMBrokerError: If the manifest's kind is not the broker's kind.
        :raises SAMValidationError: If the manifest is invalid, or has unknown keys. Pydantic may raise its own
            ``ValidationError`` instead.
        """
        if value is None:
            self._manifest = None
            return
        if isinstance(value, AbstractSAMBase):
            self._manifest = value
            self._api_version = self._manifest.apiVersion
            self.name_cached_property_setter(self._manifest.metadata.name)
            self.kind_setter(self._manifest.kind)
        elif isinstance(value, dict):
            self.manifest_data_setter(value)
            if self.manifest_data is None:
                missing = ", ".join(self.missing_manifest_sections)
                raise SmarterValueError(f"The {self.kind} manifest is not valid: it has no {missing}.")
            # build the Pydantic model now, so that an invalid manifest fails here, as the client's error.
            if not self.manifest:
                logger.warning(
                    "the %s manifest could not be built from the manifest data.",
                    self.kind,
                )
            manifest_api_version = value.get(SAMKeys.APIVERSION.value)
            if self.api_version != manifest_api_version:
                raise SmarterValueError(
                    f"cannot set manifest from dict: manifest apiVersion '{manifest_api_version}' does not match broker apiVersion '{self.api_version}'"
                )

        if self._manifest:
            self._validated = True
            self._created = True
        else:
            self._validated = False
            self._created = False
            logger.warning(
                "manifest is not set after attempt to set it. validated and created flags set to False.",
            )

    @property
    def known_name(self) -> Optional[str]:
        """
        The broker's name, as far as it is known without building the manifest.

        Log messages use it while the broker initializes, when the manifest data already contains the name but
        :attr:`name` is not set yet.

        :returns: The name, from the broker, its manifest or its manifest data, or None.
        """
        if self._name:
            return self._name
        if isinstance(self._manifest, AbstractSAMBase) and self._manifest.metadata and self._manifest.metadata.name:
            return self._manifest.metadata.name
        metadata = self.manifest_metadata
        if metadata:
            return metadata.get(SAMMetadataKeys.NAME.value)
        return None

    def send_broker_ready(self, signal: Signal) -> None:
        """
        Send a ``broker_ready`` signal, at most once per broker.

        Brokers call it from their ``ready`` property, which is read many times while a manifest is applied. The limit
        prevents the receivers from logging the same event each time.

        :param signal: The app's ``broker_ready`` signal.
        """
        if self._broker_ready_sent:
            return
        self._broker_ready_sent = True
        signal.send(sender=self.__class__, broker=self)

    @staticmethod
    def assign_changed_fields(instance: models.Model, data: SmarterDictType) -> list[str]:
        """
        Set the fields of an ORM instance whose values differ from the manifest's.

        A broker's ``apply()`` saves the instance only when this returns a field. See
        :func:`smarter.lib.django.models.utils.assign_changed_fields`.

        :param instance: The ORM instance.
        :param data: The fields from the manifest, from ``manifest_to_django_orm()``.
        :returns: The names of the fields that were set, because their values changed.
        """
        return assign_changed_fields(instance, data)

    @staticmethod
    def tags_changed(instance: models.Model, tags: list[str]) -> bool:
        """
        Return whether the tags of an ORM instance differ from the manifest's.

        See :func:`smarter.lib.django.models.utils.tags_changed`.

        :param instance: The ORM instance, which has a ``tags`` TaggableManager.
        :param tags: The manifest's tags.
        :returns: True if the instance is new, or its tags differ.
        """
        return tags_changed(instance, tags)

    ###########################################################################
    # Abstract Methods
    ###########################################################################
    def cache_invalidations(self) -> None:
        """
        Invalidate every cached value that a change to the resource makes stale.

        This implementation sends the ``cache_invalidate`` signal, with the resource's user profile. A subclass
        overrides the method to invalidate its kind's own caches, and calls this one last, because the receivers of the
        signal may read those caches.
        """

        # This should be the very last thing that happens. This Django
        # signal will potentially trigger a wide variety of cache invalidations
        # in outer concentric layers of the application, so we want to ensure
        # that all SAM resources have already invalidated in order to avoid
        # unpredictable downstream behavior.
        cache_invalidate.send(sender=self.__class__, user_profile=self.user_profile)

    @abstractmethod
    def apply(self, request: HttpRequest, *args, **kwargs) -> Optional[SmarterJournaledJsonResponse]:
        """
        Create the manifest's resource, or update it if it already exists.

        The command follows ``kubectl apply``: applying the same manifest again changes nothing. The resource is
        identified by the manifest's name and the user, so a manifest with a new name creates another resource.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, whose data is :meth:`command_result`.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMBrokerNotImplementedError: If the kind cannot be applied.
        """
        raise SAMBrokerNotImplementedError(
            message="apply() not implemented", thing=self.thing, command=SmarterJournalCliCommands.APPLY
        )

    @abstractmethod
    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Send a prompt to the resource.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, with the reply.
        :raises SAMBrokerNotImplementedError: If the kind cannot be prompted.
        """
        raise SAMBrokerNotImplementedError(
            message="prompt() not implemented", thing=self.thing, command=SmarterJournalCliCommands.PROMPT
        )

    @abstractmethod
    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an existing resource as a manifest, including its ``status``.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, whose data is the manifest.
        :raises SAMBrokerNotFoundError: If the user has no such resource, and may read none of that name.
        :raises SAMBrokerNotImplementedError: If the kind cannot be described.
        """
        raise SAMBrokerNotImplementedError(
            message="describe() not implemented", thing=self.thing, command=SmarterJournalCliCommands.DESCRIBE
        )

    @abstractmethod
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each resource that depends on this resource.

        A resource depends on this one if it refers to it, so that deleting this resource would break the other, or
        delete it too. For example, an LLMClient that lists a Guardrail in its ``spec.guardrails`` depends on that
        Guardrail. The dependent resources may belong to other users.

        A subclass usually returns ``self.dependency_brokers_for(<its ORM instance>)``, so that the result agrees with
        :meth:`dependents`, and decorates the method with :func:`memoized_dependencies`.

        .. code-block:: python

            broker = SAMGuardrailBroker(request=request, name="stupid_input", kind="Guardrail")
            for dependency in broker.dependencies():
                print(dependency.kind, dependency.name)
            # LLMClient smarter_example

        :returns: A broker for each dependent resource, or an empty list. A :class:`SAMDependencyReference` replaces a
            broker that cannot be created. See :meth:`dependency_broker`.
        """
        raise SAMBrokerNotImplementedError(message="dependencies() not implemented", thing=self.thing)

    @classmethod
    def dependents(cls, instance: MetaModelT) -> SAMDependents:
        """
        Return the rows of the resources that depend on a resource, without building brokers.

        This is the one place where a broker states which resources refer to its kind of resource. :meth:`dependencies`
        builds a broker for each of these rows. :meth:`has_dependents` only checks whether there are any, which is much
        faster: the resource lists call it for every row that they show, to decide whether the row can be deleted.

        Return lazy QuerySets where possible, so that :meth:`has_dependents` can check each with one ``EXISTS`` query.
        Rows that can only be filtered in Python may be a generator.

        .. code-block:: python

            @classmethod
            def dependents(cls, instance: Guardrail) -> SAMDependents:
                llmclients = LLMClient.objects.filter(
                    id__in=LLMClientGuardrails.objects.filter(guardrail=instance).values("llmclient_id")
                )
                return [(SAMKinds.LLM_CLIENT.value, llmclients)]

        :param instance: The resource's Django ORM instance, e.g. a Guardrail.
        :returns: The kinds and rows of the resources that depend on it, or an empty list.
        :raises SAMBrokerNotImplementedError: If the broker does not implement the method.
        """
        raise SAMBrokerNotImplementedError(message=f"{cls.__name__}.dependents() not implemented")

    @classmethod
    def has_dependents(cls, instance: MetaModelT) -> bool:
        """
        Return whether any resource depends on a resource.

        The method checks the kinds of :meth:`dependents` one at a time, and stops at the first that has a row. It
        builds no brokers, so it costs only a few ``EXISTS`` queries.

        .. code-block:: python

            if SAMGuardrailBroker.has_dependents(guardrail):
                print("an LLMClient or a Proxy uses this guardrail")

        :param instance: The resource's Django ORM instance, e.g. a Guardrail.
        :returns: True if any resource depends on it.
        :raises SAMBrokerNotImplementedError: If the broker does not implement :meth:`dependents`.
        """
        for _, rows in cls.dependents(instance):
            if dependents_exist(rows):
                return True
        return False

    @classmethod
    def references(cls, instance: MetaModelT) -> SAMDependents:
        """
        Return the rows of the resources that a resource uses, the opposite of :meth:`dependents`.

        A resource uses another if it refers to it, by name in its manifest or by a foreign key. For example, an
        LLMClient uses the Guardrails in its ``spec.guardrails``, and an SqlConnection uses the Secret that holds its
        password. Each relation that this method returns is also returned by :meth:`dependents` of the other kind.
        :func:`smarter.apps.backoffice.console.dependency_tree.dependency_tree` follows the relations recursively.

        .. code-block:: python

            @classmethod
            def references(cls, instance: MCPClient) -> SAMDependents:
                secrets = Secret.objects.filter(pk=instance.credentials_id)
                return [(SAMKinds.SECRET.value, secrets)]

        :param instance: The resource's Django ORM instance, e.g. an LLMClient.
        :returns: The kinds and rows of the resources that it uses, or an empty list. A kind of None means that each row
            has a kind of its own, in its ``kind`` field, as a plugin's ``PluginMeta`` does.
        :raises SAMBrokerNotImplementedError: If the broker does not implement the method.
        """
        raise SAMBrokerNotImplementedError(message=f"{cls.__name__}.references() not implemented")

    @property
    def dependency_tree_instance(self) -> Optional[models.Model]:
        """
        The Django ORM row that is the root of the resource's dependency tree, and that :meth:`references` accepts.

        :func:`smarter.apps.backoffice.console.dependency_tree.dependency_tree` builds the tree from it. It is
        :attr:`orm_instance`, unless the other kinds refer to a different row, as they do to a plugin's ``PluginMeta``.

        :returns: The row, or None if the resource does not exist.
        """
        return self.orm_instance

    def dependency_brokers_for(self, instance: Optional[MetaModelT]) -> List[SAMDependency]:
        """
        Return a broker for each resource that depends on a resource, according to :meth:`dependents`.

        :param instance: The resource's Django ORM instance, or None if it does not exist.
        :returns: A broker, or a reference, for each dependent resource, or an empty list if the resource does not
            exist. See :meth:`dependency_brokers`.
        """
        if instance is None:
            return []
        retval: List[SAMDependency] = []
        for kind, rows in self.dependents(instance):
            retval += self.dependency_brokers(kind, rows)
        return retval

    def dependency_broker(
        self,
        kind: str,
        instance: models.Model,
        name: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> SAMDependency:
        """
        Return a broker for one resource that depends on this resource.

        The broker is initialized from the ORM for the dependent resource's own owner, who may be another user than this
        broker's. Creating it fails if the stored data no longer validates, for example for a plugin whose model was
        removed from the list of valid models. So that one broken resource does not break the resource it depends on,
        the method then logs a warning, and returns a :class:`SAMDependencyReference` instead.

        :param kind: The SAM kind of the dependent resource, e.g. ``SAMKinds.LLM_CLIENT.value``.
        :param instance: The dependent resource's Django ORM instance, which has a ``user_profile``.
        :param name: The dependent resource's manifest name. Defaults to ``instance.name``.
        :param user_profile: The dependent resource's owner. Defaults to ``instance.user_profile``.
        :returns: A broker, or a reference if the broker cannot be created.
        :raises SAMBrokerInternalError: If no broker is registered for ``kind``.
        """
        broker_class = registry.get_broker(kind)
        if broker_class is None:
            raise SAMBrokerInternalError(f"No broker for kind {kind}", thing=self.thing)
        resource_name: str = name or getattr(instance, "name")
        user_profile = user_profile or getattr(instance, "user_profile")
        try:
            return broker_class(None, name=resource_name, kind=kind, user_profile=user_profile)
        # any error in the dependent's own data. pylint: disable=W0718
        except Exception as e:
            logger.warning(
                "could not initialize the broker of %s %s, which depends on %s %s: %s",
                kind,
                resource_name,
                self.kind,
                self.name,
                e,
            )
            return SAMDependencyReference(kind=kind, name=resource_name, user_profile=user_profile)

    def dependency_brokers(self, kind: Optional[str], instances: Iterable[models.Model]) -> List[SAMDependency]:
        """
        Return a broker for each of several resources that depend on this resource.

        :param kind: The SAM kind of the resources, e.g. ``SAMKinds.LLM_CLIENT.value``, or None if each resource has a
            kind of its own, in its ``kind`` field, as a plugin's ``PluginMeta`` does.
        :param instances: The resources' Django ORM instances.
        :returns: A broker for each resource, without duplicates, or a reference if the broker cannot be created, or if
            :meth:`dependency_references` is the caller. See :meth:`dependency_broker`.
        """
        unique = {instance.pk: instance for instance in instances}
        brokers: List[SAMDependency] = []
        for instance in unique.values():
            if kind:
                instance_kind = kind
            else:
                # a row that has its own kind, e.g. a PluginMeta, which models.Model doesn't declare
                row_kind = getattr(instance, "kind")
                instance_kind = getattr(row_kind, "value", row_kind)
            broker: SAMDependency
            if self._dependency_references_only:
                name = getattr(instance, "name")
                user_profile = getattr(instance, "user_profile")
                broker = SAMDependencyReference(kind=instance_kind, name=name, user_profile=user_profile)
            else:
                broker = self.dependency_broker(instance_kind, instance)
            brokers.append(broker)
        return brokers

    def dependency_references(self) -> List[SAMDependency]:
        """
        Return the kind, name and owner of each resource that depends on this resource, without building brokers.

        The result has the same resources as :meth:`dependencies`, but a :class:`SAMDependencyReference` in place of
        each broker. It suits callers that need nothing else, such as the ``status.dependencies`` of ``describe``, and
        the check before a deletion. A built-in resource can have many dependents, and each broker costs its own queries
        and log entries.

        The dependencies are always read from the database. Those that :func:`memoized_dependencies` has stored are
        neither used nor changed.

        :returns: A reference for each dependent resource. A broker that builds its dependencies without
            :meth:`dependency_brokers` returns brokers here too.
        """
        memoized = self._dependencies
        self._dependencies = None
        self._dependency_references_only = True
        try:
            references = self.dependencies()
        finally:
            self._dependency_references_only = False
            self._dependencies = memoized
        return references

    def verify_ownership(
        self, instance: Optional[MetaDataWithOwnershipModel], command: SmarterJournalCliCommands
    ) -> None:
        """
        Raise an error unless the user may change a resource.

        Users may change the resources that they own. An account's administrators may also change every resource in
        their account, and superusers every resource. A broker that looks up a resource among all those that the user
        can read, which include resources of other users, must call this method before it changes or deletes the
        resource.

        :param instance: The resource's row, or None if it doesn't exist yet, in which case anyone may create it.
        :param command: The command that is being processed.
        :raises SAMBrokerPermissionError: If the resource exists and the user may not change it.

        .. seealso::

            :meth:`~smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_ownership_permission_for`
        """
        if instance is None:
            return
        model_class = type(instance)
        rows = model_class.objects.filter(pk=instance.pk)
        owned = rows.with_ownership_permission_for(self.user)
        if owned.exists():
            return
        raise SAMBrokerPermissionError(
            f"{self.kind} {self.name} belongs to another user. You can only change your own {self.kind} manifests.",
            thing=self.kind,
            command=command,
        )

    def constrain_to_superuser(self, command: SmarterJournalCliCommands) -> None:
        """
        Raise an error unless the user is a superuser.

        A broker calls it before a command that changes, or reveals, what belongs to the entire platform rather than to
        one account, e.g. applying an Account, a User or a Provider.

        :param command: The command that is being processed.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        """
        user = self.user
        if isinstance(user, User) and user.is_superuser:
            return
        raise SAMBrokerPermissionError(
            f"Only superusers can {command.value} {self.kind} manifests.",
            thing=self.kind,
            command=command,
        )

    def verify_no_dependencies(self, command: Optional[SmarterJournalCliCommands] = None) -> None:
        """
        Raise an error if other resources depend on this resource.

        Call it in :meth:`delete`, before deleting anything. It reads the current dependencies, not the memoized ones.
        The error names those that the user may read, and states only the number of the others.

        :param command: The command that is being processed.
        :raises SAMBrokerDependenciesError: If any resource depends on this one.
        """
        # the current dependencies, not those memoized by @memoized_dependencies.
        dependencies = self.dependency_references()
        if dependencies:
            visible = self.visible_dependencies(dependencies)
            names = sorted(f"{dependency.kind} {dependency.name}" for dependency in visible)
            hidden = len(dependencies) - len(visible)
            if hidden:
                names.append(
                    f"{hidden} {inflect_engine.plural('resource', hidden)} in other accounts"  # type: ignore[arg-type]
                )
            raise SAMBrokerDependenciesError(
                f"Cannot delete {self.kind} {self.name}, because these resources depend on it: {', '.join(names)}. "
                "Delete them, or remove their references to it, first.",
                thing=self.kind,
                command=command,
            )

    def visible_dependencies(self, dependencies: Optional[List[SAMDependency]] = None) -> List[SAMDependency]:
        """
        Return the dependencies that the user may read.

        A dependency may belong to another account, for example an LLMClient that uses a built-in Guardrail. Superusers
        may read every dependency, and other users those of their own account.

        :param dependencies: The dependencies to filter. Defaults to :meth:`dependencies`.
        :returns: The dependencies that the user may read.
        """
        if dependencies is None:
            dependencies = self.dependencies()
        if self.user is not None and getattr(self.user, "is_superuser", False):
            return dependencies
        visible = [dependency for dependency in dependencies if self.account and dependency.account == self.account]
        return visible

    def dependencies_status(self) -> List[SmarterDictType]:
        """
        Return the ``status.dependencies`` of a manifest: the kind and name of each dependency that the user may read.

        .. code-block:: python

            broker.dependencies_status()
            # [{"kind": "LLMClient", "name": "smarter_example"}]

        :returns: A dict with the ``kind`` and ``name`` of each dependency, sorted by both.
        """
        dependencies = self.dependency_references()
        visible = self.visible_dependencies(dependencies)
        visible_sorted = sorted(visible, key=lambda d: (str(d.kind), str(d.name)))
        status = [{"kind": dependency.kind, "name": dependency.name} for dependency in visible_sorted]
        return status

    @abstractmethod
    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the resource.

        An implementation calls :meth:`verify_no_dependencies` first.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response.
        :raises SAMBrokerNotFoundError: If the resource does not exist.
        :raises SAMBrokerDependenciesError: If another resource uses it.
        :raises SAMBrokerNotImplementedError: If the kind cannot be deleted.
        """
        raise SAMBrokerNotImplementedError(
            message="delete() not implemented", thing=self.thing, command=SmarterJournalCliCommands.DELETE
        )

    @abstractmethod
    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Deploy the resource, which makes it available for use.

        A subclass that implements it also sets :attr:`deployable`.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response.
        :raises SAMBrokerNotImplementedError: If the kind cannot be deployed.
        """
        raise SAMBrokerNotImplementedError(
            message="deploy() not implemented", thing=self.thing, command=SmarterJournalCliCommands.DEPLOY
        )

    @abstractmethod
    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a complete example manifest of the kind, which users copy as a starting point.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, whose data is the manifest.
        """
        raise SAMBrokerNotImplementedError(
            message="example_manifest() not implemented",
            thing=self.thing,
            command=SmarterJournalCliCommands.MANIFEST_EXAMPLE,
        )

    @abstractmethod
    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        List the resources of the kind that the user may read.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: The query parameters, e.g. ``name`` and ``annotation``, which filter the list.
        :returns: The journaled response, with a row for each resource, and the titles of the columns.
        """
        raise SAMBrokerNotImplementedError(
            message="get() not implemented", thing=self.thing, command=SmarterJournalCliCommands.GET
        )

    @abstractmethod
    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the resource's logs.

        A kind that keeps no logs returns an empty text, with :meth:`json_response_logs`.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, whose data has the ``logs``.
        :raises SAMBrokerNotImplementedError: If the kind's logs are not implemented.
        """
        raise SAMBrokerNotImplementedError(
            message="logs() not implemented", thing=self.thing, command=SmarterJournalCliCommands.LOGS
        )

    def documents(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        List, add or remove a resource's documents.

        Only a kind that contains documents, a Vectorstore, implements it.

        :param request: The request, with any documents to add.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, with the resource's documents.
        :raises SAMBrokerNotImplementedError: For every other kind.
        """
        raise SAMBrokerNotImplementedError(
            message="documents() not implemented", thing=self.thing, command=SmarterJournalCliCommands.DOCUMENTS
        )

    @abstractmethod
    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Take the resource out of service, without deleting it.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response.
        :raises SAMBrokerNotImplementedError: If the kind cannot be undeployed.
        """
        raise SAMBrokerNotImplementedError(
            message="undeploy() not implemented", thing=self.thing, command=SmarterJournalCliCommands.UNDEPLOY
        )

    def schema(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the JSON Schema of the kind's manifest, with a link to the kind's documentation.

        The schema comes from :func:`smarter.apps.core.platform.sam.schemas.manifest_schema`. The response is journaled
        with the command ``example_manifest``.

        :param request: The request.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :returns: The journaled response, whose data is the schema.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)

        kind = required(self.kind, "kind")
        data = manifest_schema(kind, self.SAMModelClass)

        return self.json_response_ok(command=command, data=data)

    @classmethod
    def validation_errors(cls, manifest: SmarterDictType, external_checks: bool = True) -> list[SmarterDictType]:
        """Validate a manifest against the broker's Pydantic model, without saving it.

        Pydantic's errors keep their ``loc``, the path of the invalid value in the manifest.
        Errors that the model's validators raise as other exceptions, e.g. ``SAMValidationError``,
        have an empty ``loc``.

        By default the manifest is validated as one that a client sent, inside
        :func:`~smarter.apps.core.manifest.models.client_manifest_validation`, so validators that check
        something outside of the manifest also run, e.g. that an image url responds. A caller that
        must not make requests on a client's behalf, such as an anonymous endpoint, passes
        ``external_checks=False``.

        Example:

        .. code-block:: python

            SAMGuardrailBroker.validation_errors({"apiVersion": "smarter.sh/v1", "kind": "Guardrail"})
            # [{"loc": ["metadata"], "message": "Field required", "type": "missing"}, ...]

        :param manifest: The manifest, as a dict.
        :param external_checks: Whether to run the validators that check something outside of the manifest.
        :return: The manifest's errors, as dicts with a ``loc``, a ``message`` and a ``type``, or an empty list.
        """
        context = client_manifest_validation() if external_checks else contextlib.nullcontext()
        try:
            with context:
                cls._pydantic_model.model_validate(manifest)
        except ValidationError as e:
            errors = []
            for error in e.errors():
                loc = [str(part) for part in error["loc"]]
                errors.append({"loc": loc, "message": error["msg"], "type": error["type"]})
            return errors
        # pylint: disable=broad-except
        except Exception as e:
            message = getattr(e, "message", None)
            if not message:
                message = str(e)
            if not message:
                message = type(e).__name__
            return [{"loc": [], "message": message, "type": type(e).__name__}]
        return []

    ###########################################################################
    # http json response helpers
    ###########################################################################
    def _retval(
        self,
        data: Optional[SmarterDictType] = None,
        error: Optional[SmarterDictType] = None,
        message: Optional[str] = None,
    ) -> SmarterDictType:
        """
        Return the body of a response, without the keys that have no value.

        :param data: The command's result.
        :param error: The error.
        :param message: The message that the CLI displays.
        :returns: A dict with ``data``, ``error`` and ``message``, each present only if it is not empty.
        """
        retval: SmarterDictType = {}
        if data:
            retval[SmarterJournalApiResponseKeys.DATA] = data
        if error:
            retval[SmarterJournalApiResponseKeys.ERROR] = error
        if message:
            retval[SmarterJournalApiResponseKeys.MESSAGE] = message

        return retval

    def _request_or_raise(self, command: SmarterJournalCliCommands) -> HttpRequest:
        """
        Return the broker's request, which every journaled response requires.

        :param command: The command that was executed.
        :returns: The request.
        :raises SAMBrokerError: If the broker has no request.
        """
        if self.request is None:
            raise SAMBrokerError(
                message="Cannot create JSON response without a valid request object",
                thing=self.thing,
                command=command,
            )
        return self.request

    def _error_without_exception(self, error_class: type, message: str) -> SmarterDictType:
        """
        Return the ``error`` of a response for an error that the broker reports without raising an exception.

        It has the same keys as the error of a raised exception. Those that only an exception can fill, such as the
        stack trace, are None.

        :param error_class: The class of the error, e.g.
            :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotFoundError`.
        :param message: The error's description.
        :returns: The error.
        """
        error = {
            SmarterJournalApiResponseErrorKeys.ERROR_CLASS: error_class.__name__,
            SmarterJournalApiResponseErrorKeys.STACK_TRACE: None,
            SmarterJournalApiResponseErrorKeys.DESCRIPTION: message,
            SmarterJournalApiResponseErrorKeys.STATUS: "",
            SmarterJournalApiResponseErrorKeys.ARGS: None,
            SmarterJournalApiResponseErrorKeys.CAUSE: None,
            SmarterJournalApiResponseErrorKeys.CONTEXT: None,
        }
        return error

    def json_response_logs(self, logs: str = "") -> SmarterJournaledJsonResponse:
        """
        Return the successful response of ``logs``, whose data is the contract's ``CliApiLogs``.

        Every ``logs`` response has ``data.logs``. A kind that keeps no logs passes nothing, and its logs are an empty
        string. A kind whose logs are not implemented raises
        :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotImplementedError` instead, which is answered with
        ``501``.

        :param logs: The resource's logs, as text.
        :returns: The journaled response, whose data is ``{"logs": logs}``.
        :raises SAMBrokerError: If the broker has no request.
        """
        command = SmarterJournalCliCommands.LOGS
        data = CliApiLogs(logs=logs).model_dump()
        return self.json_response_ok(command=command, data=data)

    JOURNAL_RESOURCE_COMMANDS = (
        SmarterJournalCliCommands.APPLY,
        SmarterJournalCliCommands.DELETE,
        SmarterJournalCliCommands.DEPLOY,
        SmarterJournalCliCommands.DESCRIBE,
        SmarterJournalCliCommands.LOGS,
        SmarterJournalCliCommands.UNDEPLOY,
    )
    """The commands that act on one named resource, whose journal entries name it: see :meth:`journal_resource_locator`."""

    def journal_resource_locator(self, command: Optional[SmarterJournalCliCommands]) -> str:
        """
        Return the record locator of the resource that a command acts on, for ``SAMJournal.resource_locator``.

        The locator is that of the ORM meta instance, e.g. a plugin's ``PluginMeta``, or else of the ORM instance. The
        charges and usage reports of the resource use the same one, so they can be joined with the journal. The locator
        is kept once found. A caller that looks it up before a deletion, as the CLI's delete view does, can therefore
        still journal the response afterwards.

        :param command: The command.
        :returns: The locator, or an empty string if the command concerns no single resource, such as ``get``, or the
            resource does not exist.
        """
        if command not in self.JOURNAL_RESOURCE_COMMANDS:
            return ""
        if self._journal_resource_locator:
            return self._journal_resource_locator
        instance = self._orm_meta_instance or self._orm_instance
        if instance is None and self.name:
            # pylint: disable=broad-exception-caught
            try:
                instance = self.orm_meta_instance or self.orm_instance
            except Exception as e:
                # the journal entry only loses its locator: the command's own response reports any error.
                logger.debug("%s %s has no instance for its journal entry: %s", self.kind, self.name, e)
                return ""
        if instance is None or instance.pk is None:
            return ""
        record_locator = getattr(instance, "record_locator", "")
        if not isinstance(record_locator, str):
            return ""
        self._journal_resource_locator = record_locator
        return record_locator

    def json_response_ok(
        self, command: SmarterJournalCliCommands, data: Optional[SmarterDictType] = None, message: Optional[str] = None
    ) -> SmarterJournaledJsonResponse:
        """
        Return the response of a successful command, and journal it.

        The response to ``describe`` gets the resource's ``status.dependencies`` here, if the data has a ``status``. If
        they cannot be determined, a warning is logged, and the response omits them.

        :param command: The command that was executed.
        :param data: The command's result.
        :param message: The message that the CLI displays. Defaults to one that is built from the kind, name and
            command, e.g. ``Guardrail redact_card_numbers applied successfully``.
        :returns: The journaled response, with status ``200``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        data = data or {}

        operated = SmarterJournalCliCommands.past_tense().get(str(command), command)

        kind: Optional[str]
        if command == SmarterJournalCliCommands.GET:
            kind = inflect_engine.plural(self.kind)  # type: ignore
            message = message or f"{kind} {operated} successfully"
        elif command == SmarterJournalCliCommands.LOGS:
            kind = self.kind
            message = message or f"{kind} {self.name} successfully retrieved logs"
        elif command == SmarterJournalCliCommands.MANIFEST_EXAMPLE:
            kind = self.kind
            message = message or f"{kind} example manifest successfully generated"
        else:
            kind = self.kind
            message = message or f"{kind} {self.name} {operated} successfully"
        if command == SmarterJournalCliCommands.DESCRIBE and isinstance(data.get(SAMKeys.STATUS.value), dict):
            try:
                data[SAMKeys.STATUS.value]["dependencies"] = self.dependencies_status()
            except (SAMBrokerError, SAMValidationError) as e:
                logger.warning(
                    "could not add the dependencies of %s %s to its status: %s",
                    self.kind,
                    self.name,
                    e,
                )
        retval = self._retval(data=data, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.OK, safe=False
            )

    def json_response_err_readonly(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that would change a read-only resource, and journal it.

        :param command: The command that was refused.
        :returns: The journaled response, with status ``405``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = f"{self.kind} {self.name} is read-only"

        error = self._error_without_exception(SAMBrokerReadOnlyError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.METHOD_NOT_ALLOWED
            )

    def json_response_err_notimplemented(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that the kind does not support, and journal it.

        :param command: The command that was refused.
        :returns: The journaled response, with status ``501``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = f"command not implemented for {self.kind} resources"
        error = self._error_without_exception(SAMBrokerNotImplementedError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.NOT_IMPLEMENTED
            )

    def json_response_err_notready(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that the broker lacks the information to execute, and journal it.

        :param command: The command that was refused.
        :returns: The journaled response, with status ``400``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = f"{self.kind} {self.name} not ready"
        error = self._error_without_exception(SAMBrokerNotReadyError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.BAD_REQUEST
            )

    def json_response_err_notfound(
        self, command: SmarterJournalCliCommands, message: Optional[str] = None
    ) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command for a resource that does not exist, and journal it.

        :param command: The command that was refused.
        :param message: The message that the CLI displays. Defaults to one that names the resource.
        :returns: The journaled response, with status ``404``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        message = message or f"{self.kind} {self.name} not found"
        error = self._error_without_exception(SAMBrokerNotFoundError, message)
        retval = self._retval(error=error, message=message)
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(
                request=request, thing=self.thing, command=command, data=retval, status=HTTPStatus.NOT_FOUND
            )

    def json_response_err(self, command: SmarterJournalCliCommands, e: Exception) -> SmarterJournaledJsonResponse:
        """
        Return the response to a command that failed with an unexpected exception, and journal it.

        The error has the structure of every error of the CLI API, including the stack trace, which the CLI can display
        in several formats.

        :param command: The command that failed.
        :param e: The exception that was raised.
        :returns: The journaled response, with status ``500``.
        :raises SAMBrokerError: If the broker has no request.
        """
        request = self._request_or_raise(command)
        stack_trace = "".join(traceback.format_exception(type(e), e, e.__traceback__))
        with journal_resource(self.journal_resource_locator(command)):
            return SmarterJournaledJsonErrorResponse(
                request=request,
                thing=self.thing,
                command=command,
                e=e,
                stack_trace=stack_trace,
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    ###########################################################################
    # data transformation helpers
    ###########################################################################
    def set_and_verify_name_param(self, *args, command: Optional[SmarterJournalCliCommands] = None, **kwargs) -> None:
        """
        Set the broker's name from the ``name`` keyword argument, if it has one.

        Nothing is verified, and nothing is raised: without a ``name``, the broker keeps its name.

        :param args: Not used.
        :param command: The command being executed. Not used.
        :param kwargs: The command's keyword arguments, which may have a ``name``.
        """
        name = kwargs.get("name")
        if name:
            self.name_cached_property_setter(name)

    # pylint: disable=W0212
    def get_model_titles(self, serializer: ModelSerializer) -> Optional[list[dict[str, str]]]:
        """
        Return the names and types of a serializer's fields, from which the CLI builds the columns of a ``get`` table.

        The names are in camelCase, to match the keys of the items that :meth:`get` returns.

        :param serializer: An instance of the resource's serializer.
        :returns: A dict with the ``name`` and the ``type`` of each field, e.g. ``{"name": "createdAt", "type":
            "DateTimeField"}``.
        """
        fields_and_types: list[dict[str, str]] = []
        for field_name, field in serializer.fields.items():
            # the field name is camelCased to match the keys of the camelCased items that get() returns
            item = {"name": self.to_camel_case(field_name), "type": type(field).__name__}
            if isinstance(item, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in item.items()):
                fields_and_types.append(item)
            else:
                logger.warning(
                    "skipping field %s: expected dict with str keys and str values but got: %s",
                    field_name,
                    item,
                )
        return fields_and_types

    def filter_by_annotation_selector(self, queryset: QuerySetType, kwargs: SmarterDictType) -> QuerySetType:
        """
        Filter a ``get`` command's resources by the annotation selector in its query parameters.

        The selector is the ``annotation`` query parameter, which may be repeated, e.g.
        ``?annotation=acme.com/crm-account-id=A-10042&annotation=!acme.com/archived``. Every
        requirement must match. See :mod:`smarter.apps.core.annotation.selectors`.

        :param queryset: The resources that the requester may read.
        :param kwargs: The ``get`` command's keyword arguments, which hold the query parameters.
        :raises smarter.apps.core.annotation.validation.SmarterAnnotationError: If the selector is invalid, which is a 400.
        :returns: The resources that match the selector.
        """
        return filter_by_annotations(queryset, kwargs.get(ANNOTATION_SELECTOR_PARAM))

    def clean_cli_param(self, param: Any, param_name: str = "unknown", url: Optional[str] = None) -> Optional[str]:
        """
        Clean a cli parameter: strip a string's whitespace, and turn an empty string into None.

        A parameter that is not a string is logged as a warning. A list becomes its first element,
        and any other value is returned unchanged.

        :param param: The param to clean.
        :param param_name: The name of the param, for logging purposes.
        :param url: The url from which the param was extracted, for logging purposes.
        :return: The cleaned param.
        """
        if isinstance(param, str):
            retval: Optional[str] = param.strip()
            if not retval:
                logger.warning(
                    "param <%s> is an empty string, setting to None for url: %s",
                    param_name,
                    url,
                )
                retval = None
            return retval

        logger.warning(
            "param: <%s>. Expected str but got type: %s (%s) for url: %s",
            param_name,
            type(param),
            param,
            url,
        )
        if isinstance(param, list):
            first_element = param[0]
            logger.warning(
                "set param <%s> to first element of list: %s for url: %s",
                param_name,
                param,
                url,
            )
            return first_element
        return param

    def readable_by_name(
        self,
        model_class: Type[MetaDataWithOwnershipModel],
        owned: Optional[MetaDataWithOwnershipModel],
        name: Optional[str] = None,
    ) -> Optional[MetaDataWithOwnershipModel]:
        """
        Return the resource to describe: the user's own, or else another one of that name that the user may read.

        ``get`` lists every resource that the user may read, including the shared ones, such as the built-in Guardrails,
        and ``describe`` must find each of them by the name that ``get`` returned. Don't use this method for ``apply``
        or ``delete``, which act only on the user's own resource.

        :param model_class: The resource's Django model.
        :param owned: The user's own resource of this name, if any.
        :param name: The resource's name. Defaults to the broker's name.
        :returns: The resource, or None if the user may read none of this name.
        """
        if owned is not None:
            return owned
        name = name or self.name
        if not name or not self.user_profile:
            return None
        readable = model_class.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        resource = readable.filter(name=name).order_by("pk").first()
        return resource

    def command_result(self) -> SmarterDictType:
        """
        Return the ``data`` of the response to a command that changed the resource, such as ``apply``.

        It contains only what identifies the resource. Never return :meth:`to_json` to a client, because it includes the
        broker's request, authentication and cache key.

        :returns: The resource's API version, kind and name.
        :raises SAMBrokerInternalError: If the broker has no kind.
        """
        if not self.kind:
            raise SAMBrokerInternalError(f"{self.__class__.__name__} {self.name} has no kind")
        return SAMBrokerCommandResult(apiVersion=self.api_version, kind=self.kind, name=self.name).dump()

    def to_json(self) -> SmarterDictType:
        """
        Return the broker's state as a dict with sorted keys, for logging.

        It includes the broker's internal state, such as its request, authentication and cache key, so it must never be
        returned to a client. Use :meth:`command_result` for that.

        :returns: The state, which can be serialized as JSON.
        """
        orm_instance_obj = None
        if self.orm_instance:
            serialized = serializers.serialize("json", [self.orm_instance])
            try:
                if serialized:
                    orm_instance_obj = json.loads(serialized)[0]
            # pylint: disable=W0703
            except Exception:
                logger.warning(
                    "failed to serialize orm_instance: %s",
                    serialized,
                )

        api_version = self.api_version
        kind = self.kind
        name = self.name
        manifest = self.manifest
        if isinstance(manifest, AbstractSAMBase):
            manifest = manifest.model_dump()
        orm_model_class_name = None
        if self.ORMModelClass:
            orm_model_class_name = self.ORMModelClass.__name__
        serializer_class_name = None
        if self.SerializerClass:
            serializer_class_name = self.SerializerClass.__name__

        state = {
            "api_version": api_version,
            "kind": kind,
            "name": name,
            "manifest": manifest,
            "orm_model_class": orm_model_class_name,
            "serializer_class": serializer_class_name,
            "orm_instance": orm_instance_obj,
            **super().to_json(),
        }
        return self.sorted_dict(state)

    def log_abstract_broker_state(self) -> None:
        """
        Log the broker's state, at DEBUG.

        The state includes the broker's readiness and its ORM instance, which cost queries, so it is computed only if
        DEBUG messages are logged. A broker that is not ready is logged at DEBUG as well. See
        :attr:`is_ready_abstract_broker`.
        """
        if not logger.should_log(logging.DEBUG):
            return
        state = {
            "ready": self.ready,
            "name": self.known_name,
            "manifest": bool(self._manifest),
            "manifest_data": self._manifest_data is not None,
            "orm_instance": bool(self.orm_instance),
            "request": self.url,
            "user_profile": self.user_profile,
        }
        logger.debug(
            "%s broker is %s: %s",
            self.kind,
            self.abstract_broker_ready_state,
            logging.SmarterFormattedText.json(state),
        )


# pylint: disable=W0246
class BrokerNotImplemented(AbstractBroker):
    """
    A placeholder for the broker of a kind that has none.

    It cannot be instantiated: the constructor always raises
    :class:`~smarter.lib.manifest.broker.error_classes.SAMBrokerNotImplementedError`, whose message says that no broker
    class exists for the kind. The caller therefore receives the same error as for a command that an existing broker
    does not support. Each method delegates to :class:`AbstractBroker`, whose implementation raises the error too.
    """

    # pylint: disable=W0231,R0913
    def __init__(
        self,
        request=None,
        api_version=None,
        account=None,
        name=None,
        kind=None,
        manifest=None,
        file_path=None,
        url=None,
    ):

        raise SAMBrokerNotImplementedError(
            message="No broker class has been implemented for this kind of manifest.",
            thing=None,
            command=None,
        )

    @property
    def ORMModelClass(self) -> Type[MetaDataWithOwnershipModel]:
        """
        Not implemented.

        :raises SAMBrokerNotImplementedError: Always.
        """
        raise SAMBrokerNotImplementedError(
            message="Subclasses must implement the ORMModelClass", thing=self.thing, command=None
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """
        Not implemented.

        :raises SAMBrokerNotImplementedError: Always.
        """
        raise SAMBrokerNotImplementedError(
            message="Subclasses must implement the SerializerClass", thing=self.thing, command=None
        )

    @property
    def manifest(self) -> Optional[Union[AbstractSAMBase, SmarterDictType]]:
        """
        Not implemented.

        :raises SAMBrokerNotImplementedError: Always.
        """
        raise SAMBrokerNotImplementedError("Subclasses must implement the manifest property.")

    def prompt(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.prompt`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().prompt(request, *args, **kwargs)

    def dependencies(self) -> List[SAMDependency]:
        """Delegate to :meth:`AbstractBroker.dependencies`."""
        return super().dependencies()

    def delete(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.delete`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().delete(request, *args, **kwargs)

    def deploy(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.deploy`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().deploy(request, *args, **kwargs)

    def describe(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.describe`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().describe(request, *args, **kwargs)

    def example_manifest(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.example_manifest`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().example_manifest(request, *args, **kwargs)

    def get(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.get`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().get(request, *args, **kwargs)

    def logs(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.logs`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().logs(request, *args, **kwargs)

    def documents(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.documents`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().documents(request, *args, **kwargs)

    def undeploy(self, request: SmarterRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delegate to :meth:`AbstractBroker.undeploy`.

        :param request: The request.
        :param args: Passed through.
        :param kwargs: Passed through.
        """
        return super().undeploy(request, *args, **kwargs)
