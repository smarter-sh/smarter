"""
The tenth layer of the abstract broker: the commands of the Smarter CLI, with one method for each.

The view that receives ``smarter deploy`` knows only that every broker has a ``deploy()``. This layer is that agreement:
it declares the commands, and each kind's broker implements them.

Most are abstract, so the author of a new broker has to decide what each command means for the kind. Where it has no
meaning, such as ``deploy`` for a Secret, the broker raises ``SAMBrokerNotImplementedError``, and the person who sent
the command receives a clear answer.

``schema()`` is implemented here for every kind, because the JSON Schema comes from the kind's Pydantic model. A command
that changes a resource calls ``cache_invalidations()`` afterwards.
"""

from abc import abstractmethod
from typing import (
    Any,
    Optional,
)

from django.http import HttpRequest

from smarter.apps.core.account.signals import cache_invalidate
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.platform.sam.schemas import manifest_schema
from smarter.lib import logging
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerNotImplementedError,
)
from smarter.lib.typing import required

from .responses import BrokerResponses
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerCommands(BrokerResponses[ModelT, MetaModelT]):
    """
    The commands that a broker carries out for a user of the Smarter CLI.

    It is the tenth layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    Every command receives the request, and returns a journaled response. A subclass for a kind implements each abstract
    command.
    """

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
