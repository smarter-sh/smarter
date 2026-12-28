"""
Determine whether waffle switches can be read from the database.

Loggers check switches from the moment that their modules are imported, which is often before the database is available,
e.g. while the first migration of a new installation runs, or in a build of the Docker image. :func:`is_database_ready`
lets the caller treat the switches as inactive in that case, instead of failing.
"""

from django.core.exceptions import SynchronousOnlyOperation
from django.db import connections
from django.db.utils import OperationalError, ProgrammingError


# pylint: disable=C0115
class DbState:
    """
    The result of :func:`is_database_ready` for the current process.

    Once the database is ready, it is assumed to remain so, and the check isn't repeated.
    """

    ready = False
    """Whether the check has succeeded."""


db_state = DbState()
"""The only instance of :class:`DbState`."""


def is_database_ready(alias: str = "default") -> bool:
    """
    Return whether the database accepts connections and contains the ``waffle_switch`` table.

    A positive result is stored for the lifetime of the process, and the check isn't repeated. In an async context, in
    which Django doesn't permit database access, the function returns False instead of raising an exception.

    :param alias: The alias of the database.
    :returns: True if the database is ready.
    """

    if db_state.ready:
        return True
    try:
        # Ensure the connection is usable. ie the DB server is up
        connection = connections[alias]
        connection.ensure_connection()
        # Check if the waffle_switch table exists
        if "waffle_switch" not in connection.introspection.table_names():
            return False
        db_state.ready = True
        return db_state.ready
    except (OperationalError, SynchronousOnlyOperation):
        # we'll get SynchronousOnlyOperation whenever an ASGI asynchronous
        # context tries to interact with the database. Main culprit is middleware.
        return False
    except ProgrammingError:
        return False
