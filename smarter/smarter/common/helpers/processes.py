"""
Helpers for code that must run in only one of a server's worker processes.

With ``--workers``, Uvicorn imports the application in every worker process, so code that runs on import, such as the
startup banner, runs once per worker. This module uses only the standard library, so that
:mod:`smarter.common.conf.settings` can import it before Django is set up.
"""

import multiprocessing
import os
import tempfile


def is_first_worker(name: str) -> bool:
    """
    Return whether this process is the first of its server's workers to call this function with ``name``.

    The workers of a Uvicorn server share a parent process, and the first one to create a marker file for the name and
    the parent's process id is the first worker. A process that :mod:`multiprocessing` didn't start, such as Uvicorn
    without ``--workers``, a Celery worker or ``manage.py``, is always the first.

    :param name: An identifier of the action that must run once, e.g. ``startup-banner``. It is used in a file name.
    :returns: True if this process is the first, or if the marker file can't be created.
    """
    if multiprocessing.parent_process() is None:
        return True
    marker = os.path.join(tempfile.gettempdir(), f"smarter-{name}-{os.getppid()}")
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    except OSError:
        return True
    os.close(fd)
    return True


__all__ = ["is_first_worker"]
