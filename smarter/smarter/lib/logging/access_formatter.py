"""
The formatter of uvicorn's access log.

It is separate from :mod:`smarter.lib.logging.formatters`, so that processes that don't log HTTP requests don't import
uvicorn.
"""

import logging

from uvicorn.logging import AccessFormatter

from .formatters import mask_session_keys


class SmarterAccessFormatter(AccessFormatter):
    """Format an access log record as uvicorn does, and mask the session keys in the result."""

    def format(self, record: logging.LogRecord) -> str:
        """
        Format an access log record.

        :param record: The log record of the ``uvicorn.access`` logger.
        :returns: The message, with session keys masked.
        """
        text = super().format(record)
        return mask_session_keys(text)


__all__ = ["SmarterAccessFormatter"]
