"""
The abstract broker itself: :class:`AbstractBroker`, which adds the constructor to its layers.

A broker can be created from a manifest, from a manifest file, or from the name of an existing resource. The constructor
gives what it receives to the layers that handle it:

1. It sets the format, the name and the kind, which the other steps need.
2. It finds the request, the user, the account and the user profile among the arguments, for
   :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`.
3. It sets the manifest, or reads it from the file. Without either, it looks up the resource in the database.

The module also defines when two brokers are equal, and the JSON that describes a broker's state.
"""

from typing import (
    Any,
    Optional,
    Union,
    cast,
)

from django.core import serializers
from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest
from requests import PreparedRequest
from rest_framework.request import Request

from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
)
from smarter.common.api import SmarterApiVersions
from smarter.lib import json, logging
from smarter.lib.manifest.enum import SAMMetadataKeys
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType

from .commands import BrokerCommands
from .types import MetaModelT, ModelT
from .utils import first_arg_of_type, should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class AbstractBroker(BrokerCommands[ModelT, MetaModelT]):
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

    # a property, not SmarterHelperMixin's classproperty, so that the name has the instance's id.
    @property
    def formatted_class_name(self) -> str:  # type: ignore[override]  # pylint: disable=arguments-renamed
        """The name ``AbstractBroker`` with the instance's id, formatted for log messages."""
        return self.formatted_text(f"{__package__}.{AbstractBroker.__name__}[{id(self)}]")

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
