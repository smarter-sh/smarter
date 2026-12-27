"""
The first layer of the abstract broker: what a broker holds while it carries out a command.

A broker is created for one request. It finds its resource step by step, from the manifest or from the database, and
keeps each result for the steps that follow. This layer declares the attributes that hold the results, and gives access
to the simplest of them:

- **The request**: ``request``, its query parameters in ``params``, and its URL in ``uri``.
- **The kind**: ``kind``, which must be one that Smarter knows, and ``thing``, its name in the Smarter Journal.
- **The format**: ``api_version``.
- **How the broker began**: ``created`` and ``is_valid``.

The request's user, account and user profile come from
:class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, on which the layer is built.
"""

from abc import ABC
from typing import (
    ClassVar,
    Generic,
    List,
    Optional,
    Type,
    Union,
)
from urllib.parse import parse_qs, urlparse

from django.http import HttpRequest, QueryDict
from requests import PreparedRequest

from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.journal.enum import (
    SmarterJournalThings,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .dependency_types import SAMDependency
from .types import KNOWN_KINDS, MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerState(ABC, SmarterRequestMixin, Generic[ModelT, MetaModelT]):
    """
    The attributes of a broker, and the request and the kind of resource for which it was created.

    It is the first layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it. The other layers read and set its attributes, whose names begin with an underscore. Code
    outside the broker uses the properties.

    A subclass for a kind sets two attributes: ``_pydantic_model``, the Pydantic model of the kind's manifests, and
    :attr:`deployable`, if its resources can be deployed.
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
