"""
Simulate the environment variables of a restricted worker.

A restricted worker, i.e. the tool worker or the Extension worker, has no database and no access to the platform's
credentials. ``Settings(database_unavailable=True)`` raises an exception if such credentials are present, or if
``SERVICE_TYPE`` is that of another service, and both are the case in the container that runs the tests.
:func:`as_restricted_worker` removes these variables temporarily.
"""

import os
from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import patch

from cryptography.fernet import Fernet

from smarter.common.conf import Settings
from smarter.common.conf.credentials import is_credential, may_hold
from smarter.common.conf.env import environment_variables
from smarter.common.const import SmarterKubernetesPodKinds

SERVICE_TYPE_VARIABLE = "SERVICE_TYPE"
"""The environment variable that contains the type of service."""


RESTRICTED_WORKER_KEY_VARIABLES = {
    SmarterKubernetesPodKinds.WORKER_TOOLS: "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS",
    SmarterKubernetesPodKinds.WORKER_EXTENSIONS: "SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS",
}
"""The environment variable with the encryption keys for tool calls, which each restricted worker requires."""


def forbidden_credential_variables(kind: str = SmarterKubernetesPodKinds.WORKER_TOOLS) -> list[str]:
    """
    Return the environment variables of the credentials that a restricted worker must not have.

    :param kind: The restricted worker.
    :returns: The names of the variables, e.g. ``SMARTER_APP_PROVIDER_OPENAI_API_KEY``.
    """
    retval: list[str] = []
    for name, field in Settings.model_fields.items():
        if not is_credential(field):
            continue
        if may_hold(field, kind):
            continue
        retval.extend(environment_variables(name, field))
    return retval


@contextmanager
def as_restricted_worker(kind: str = SmarterKubernetesPodKinds.WORKER_TOOLS) -> Generator[None]:
    """
    Context manager that provides the environment variables of a restricted worker.

    It removes the credentials that the worker must not have, as well as ``SERVICE_TYPE``, and generates an encryption
    key for tool calls if there is none. The previous environment is restored at the end.

    .. code-block:: python

        with as_restricted_worker():
            settings = Settings(database_unavailable=True)

    :param kind: The restricted worker.
    :returns: A context manager without a value.
    """
    remaining = dict(os.environ)
    for variable in forbidden_credential_variables(kind):
        remaining.pop(variable, None)
    remaining.pop(SERVICE_TYPE_VARIABLE, None)
    key_variable = RESTRICTED_WORKER_KEY_VARIABLES[kind]
    if not remaining.get(key_variable):
        remaining[key_variable] = Fernet.generate_key().decode("ascii")
    with patch.dict(os.environ, remaining, clear=True):
        yield


__all__ = [
    "RESTRICTED_WORKER_KEY_VARIABLES",
    "SERVICE_TYPE_VARIABLE",
    "as_restricted_worker",
    "forbidden_credential_variables",
]
