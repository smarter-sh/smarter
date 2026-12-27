"""
The third layer of the abstract broker: the name of the resource.

A resource is identified by its kind, its name and its owner. The name can arrive in several ways: ``smarter apply`` has
it in the manifest, and ``smarter describe`` in the request. This layer finds it wherever it is, and keeps it, so that
the following layers can look up the resource.

``name`` is the property to use. ``known_name`` returns the name only if it is already at hand, for the log messages of
a broker that is still being initialized.
"""

from typing import (
    Optional,
)

from django.http import QueryDict

from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.manifest.enum import SAMMetadataKeys

from .manifest_data import BrokerManifestData
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerIdentity(BrokerManifestData[ModelT, MetaModelT]):
    """
    The name of the broker's resource, and the broker's text representation, which contains it.

    It is the third layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    :attr:`name` finds the name in the broker's arguments, its manifest or its request. A command that receives the name
    as a parameter sets it with :meth:`set_and_verify_name_param`.
    """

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
