"""A check of whether the database is ready for waffle."""

from django.core.exceptions import SynchronousOnlyOperation
from django.db import connections
from django.db.utils import OperationalError, ProgrammingError


# pylint: disable=C0115
class DbState:
    """Process-wide state, which records whether :func:`is_database_ready` has succeeded."""

    ready = False


db_state = DbState()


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
