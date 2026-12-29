"""
The placeholder for the broker of a kind that has none.

Every kind of resource is expected to have a broker. :class:`BrokerNotImplemented` stands in for a missing one: code
that creates it receives an error that states the cause.
"""

from typing import (
    List,
    Optional,
    Type,
    Union,
)

from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
)
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerNotImplementedError,
)
from smarter.lib.typing import SmarterDictType

from .broker import AbstractBroker
from .dependency_types import SAMDependency
from .types import SmarterRequest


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
        """
        Raise an error, whatever the arguments, which are those of a broker.

        :param request: Unused.
        :param api_version: Unused.
        :param account: Unused.
        :param name: Unused.
        :param kind: Unused.
        :param manifest: Unused.
        :param file_path: Unused.
        :param url: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """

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
