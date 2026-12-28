"""
Management of database connections in threads that run outside the request cycle.

Django opens one database connection per thread, on first use, and closes expired connections at the start and end of
each request. These signals don't reach threads that run other work, such as those of a ``ThreadPoolExecutor``, or of
the event loop's default executor, which ``sync_to_async(..., thread_sensitive=False)`` uses. Their connections remain
open and are reused by the next task in the same thread. If the server has closed the connection in the meantime, e.g.
after MariaDB's ``wait_timeout`` (8 hours) or a restart, that task fails with ``(2006, "MySQL server has gone away")``.

Such tasks must therefore call :func:`close_thread_connections` when they finish.
"""

from django.db import connections


def close_thread_connections() -> None:
    """
    Close all database connections of the current thread.

    Call it in a ``finally`` block at the end of a task that runs outside the request cycle. Django opens a new
    connection when the thread next queries the database.

    A connection with an active transaction (an ``atomic`` block) remains open, so that the transaction isn't
    interrupted.
    """
    for connection in connections.all(initialized_only=True):
        if not connection.in_atomic_block:
            connection.close()


__all__ = ["close_thread_connections"]
