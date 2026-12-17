"""
The process environment that a test needs to build ``Settings`` as a restricted worker's.

The tests run in ``smarter-api``, whose environment holds the platform's credentials, from ``.env``, and its own
kind of pod, ``SERVICE_TYPE=api``. A test that builds ``Settings(database_unavailable=True)``, to stand in for the
tool worker or the Extension worker, would be refused twice: by
:meth:`~smarter.common.conf.settings.Settings.check_restricted_worker_credentials`, since a real restricted worker
is never given those credentials, and by :meth:`~smarter.common.conf.settings.Settings.check_service_type`, since
an api server has a database. :func:`as_restricted_worker` takes both out of the environment for the duration of
a ``with`` block, as a deployment never put them in a restricted worker's.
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
"""The environment variable of the kind of pod, which a test's stand-in worker sets itself, if at all."""


RESTRICTED_WORKER_KEY_VARIABLES = {
    SmarterKubernetesPodKinds.WORKER_TOOLS: "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS",
    SmarterKubernetesPodKinds.WORKER_EXTENSIONS: "SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS",
}
"""The variable of each restricted worker's own tool-call keys, without which it refuses to start (issue #1293)."""


def forbidden_credential_variables(kind: str = SmarterKubernetesPodKinds.WORKER_TOOLS) -> list[str]:
    """
    Return the environment variables of every credential that a restricted worker must not hold.

    :param kind: The restricted worker: the tool worker, by default, or the Extension worker.
    :returns: The variables' names, e.g. ``SMARTER_APP_PROVIDER_OPENAI_API_KEY``.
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
    Make the environment, inside the ``with`` block, one that a restricted worker could have.

    It removes every credential that the worker must not hold, and the test process's own kind of pod,
    ``SERVICE_TYPE``. It keeps the Redis password, and the worker's own tool-call keys, or gives it a new key
    when the environment has none, since the worker refuses to start without one. The rest of the environment
    is left alone.

    :param kind: The restricted worker: the tool worker, by default, or the Extension worker.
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
