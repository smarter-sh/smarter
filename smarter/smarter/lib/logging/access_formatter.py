"""
Mask the chat session keys in the access log of the web server.

Uvicorn logs the URL of every request, and the URL of a chat can contain its session key, which grants access to the
conversation. :class:`SmarterAccessFormatter` replaces uvicorn's own formatter in the ``LOGGING`` setting.

The class is separate from :mod:`smarter.lib.logging.formatters`, so that processes that don't log HTTP requests, such
as Celery workers, don't import uvicorn.
"""

import logging

from uvicorn.logging import AccessFormatter

from .formatters import mask_session_keys


class SmarterAccessFormatter(AccessFormatter):
    """
    Format the records of uvicorn's access log, and mask the session keys in them.

    The format is that of uvicorn's ``AccessFormatter``, with placeholders such as ``%(client_addr)s`` and
    ``%(status_code)s``.
    """

    def format(self, record: logging.LogRecord) -> str:
        """
        Format an access log record.

        :param record: The log record of the ``uvicorn.access`` logger.
        :returns: The message, with session keys masked.
        """
        text = super().format(record)
        return mask_session_keys(text)


__all__ = ["SmarterAccessFormatter"]
