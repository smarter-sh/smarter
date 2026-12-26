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

**How the class is built**

:class:`AbstractBroker` is built in layers, one module each, and each layer subclasses the one before it:

1. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.state`: the attributes, the request and the kind.
2. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.manifest_data`: the manifest as the client sent it.
3. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.identity`: the name of the resource.
4. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.manifest`: the validated manifest, and its conversion
   to a row's fields.
5. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.orm`: the resource's row in the database.
6. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.permissions`: whether the user may change the
   resource.
7. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.dependencies`: the resources that use this one, and
   those that it uses.
8. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.readiness`: whether the broker can carry out a
   command.
9. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.responses`: the journaled JSON responses.
10. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.commands`: the commands of the CLI.
11. :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.broker`: :class:`AbstractBroker` itself, with its
    constructor.

The layers share :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.types`,
:mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.utils` and
:mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.dependency_types`. Other code imports from
:mod:`smarter.apps.core.manifest.broker`.
"""

from .broker import AbstractBroker
from .dependency_types import (
    SAMDependency,
    SAMDependencyReference,
    SAMDependents,
    dependents_exist,
    memoized_dependencies,
    rows_that_find,
    rows_with_pk,
)
from .not_implemented import BrokerNotImplemented
from .types import KNOWN_KINDS, SUPPORTED_API_VERSIONS, SmarterRequest
from .utils import first_arg_of_type, should_log

__all__ = [
    "KNOWN_KINDS",
    "SUPPORTED_API_VERSIONS",
    "AbstractBroker",
    "BrokerNotImplemented",
    "SAMDependency",
    "SAMDependencyReference",
    "SAMDependents",
    "SmarterRequest",
    "dependents_exist",
    "first_arg_of_type",
    "memoized_dependencies",
    "rows_that_find",
    "rows_with_pk",
    "should_log",
]
