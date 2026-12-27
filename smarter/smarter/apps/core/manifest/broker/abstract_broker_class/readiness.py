"""
The eighth layer of the abstract broker: whether the broker has what it needs to carry out a command.

A broker can be created with very little, and still be useful: ``smarter get`` lists all resources of a kind, and needs
only the kind. Other commands need a particular resource. They ask ``ready`` first, and report an error if it is False.

A broker is ready if its request is, and if it has a manifest or an existing resource. A request for an example manifest
or a JSON Schema is sufficient by itself. A broker that is ready stays ready.

The layer also sends a kind's ``broker_ready`` signal, and logs the state of a new broker while the ``MANIFEST_LOGGING``
waffle switch is on.
"""

from django.dispatch import Signal

from smarter.lib import logging

from .dependencies import BrokerDependencies
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerReadiness(BrokerDependencies[ModelT, MetaModelT]):
    """
    The readiness of the broker, which also decides whether the broker is true in a condition.

    It is the eighth layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    :attr:`ready` is the property to use, or simply ``if broker:``. If a broker is unexpectedly not ready, turn on the
    ``MANIFEST_LOGGING`` waffle switch, and the log states each reason.
    """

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

    def __bool__(self) -> bool:
        """
        Return True if the broker is ready for operations.

        :return: True if the broker is ready for operations.
        """
        return self.ready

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
