"""
Logging filters for Django's ``LOGGING`` setting.

- :class:`HealthCheckFilter` suppresses uvicorn's access log records of health check requests.
- :class:`AccessLogQueryFilter` masks sensitive query parameters, such as a chat's ``session_key``, in uvicorn's access
  log records.
- :class:`AsyncioShieldedCancelFilter` suppresses the errors that asyncio logs when a client disconnects during a
  request.
"""

import asyncio

from smarter.common.mixins import SmarterHelperMixin

# The module, not the smarter.common.utils package, which imports much more: Django loads these
# filters while it configures logging, before its apps are ready.
from smarter.common.utils.utils import mask_url_query
from smarter.lib import logging


class HealthCheckFilter(logging.Filter, SmarterHelperMixin):
    """
    Suppress uvicorn's access log records of health check requests, such as ``/healthz/`` and ``/readiness/``.

    The filter applies only to records of the ``uvicorn.access`` logger. It normalizes the request path by removing its
    leading and trailing slashes and converting it to lower case, and suppresses the record if the result equals one of
    :attr:`~smarter.common.mixins.helper_mixin.SmarterHelperMixin.health_check_urls`. A path that only contains a health
    check path, e.g. ``/api/healthz/extra/``, is not suppressed.

    **Example:**

    .. code-block:: python

        LOGGING = {
            "filters": {
                "health_check": {
                    "()": "smarter.lib.logging.filters.HealthCheckFilter",
                },
            },
            "handlers": {
                "default": {
                    "class": "logging.StreamHandler",
                    "filters": ["health_check"],
                },
            },
        }
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Return whether to emit a log record.

        The request path is the third item of a uvicorn access log record's ``args``:

        .. code-block:: python

            (
                "192.168.9.92:60250",   # client address
                "GET",                  # HTTP method
                "/healthz/",            # path
                "1.1",                  # HTTP version
                200,                    # status code
            )

        Records of other loggers, and records without a readable path, are emitted.

        :param record: The log record.
        :returns: False if the record is a uvicorn access log record of a health check request, otherwise True.
        """
        # belt & suspenders check to be extra sure we only filter Uvicorn
        # access logs and avoid any potential issues with non-standard log records
        if record.name != "uvicorn.access":
            return True
        # it's nearly impossible for this to not be a list/tuple, but we check
        # just in case to avoid any potential issues
        if not isinstance(record.args, (list, tuple)):
            return True

        try:
            path = record.args[2]  # /healthz/ or /readiness/ etc.
            if not isinstance(path, str):
                # ditto here. it's virtually inconceivable that this could be
                # something other than a string, but we check just in case
                return True
            path = path.strip("/").lower()  # normalized path
        except (IndexError, TypeError):
            return True

        return path not in self.health_check_urls


class AccessLogQueryFilter(logging.Filter):
    """
    Mask the sensitive query parameters in uvicorn's access log records.

    Uvicorn logs the path of each request with its query string. Chat clients send their session key in the query
    string, e.g. ``POST /api/v1/llm-clients/<id>/config/?session_key=<key>``, and the key grants access to the chat. The
    filter replaces the path of each ``uvicorn.access`` record with the result of
    :func:`~smarter.common.utils.mask_url_query`, e.g. ``?session_key=****325c05``. It emits every record.

    Attach the filter to the ``uvicorn.access`` logger rather than to a handler, so that the record is masked before any
    handler receives it.

    **Example:**

    .. code-block:: python

        LOGGING = {
            "filters": {
                "access_log_query": {
                    "()": "smarter.lib.logging.filters.AccessLogQueryFilter",
                },
            },
            "loggers": {
                "uvicorn.access": {
                    "filters": ["access_log_query"],
                },
            },
        }
    """

    path_index = 2
    """The index of the request path in the ``args`` of a uvicorn access log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Mask the sensitive query parameters in the path of a uvicorn access log record.

        **Example:**

        .. code-block:: python

            args = ("127.0.0.1:1", "POST", "/config/?session_key=77846410f51045319bd666642e325c05", "1.1", 200)
            record = logging.makeLogRecord({"name": "uvicorn.access", "msg": '%s - "%s %s HTTP/%s" %d', "args": args})
            AccessLogQueryFilter().filter(record)  # True
            record.args[2]                         # "/config/?session_key=****325c05"

        :param record: The log record. Its ``args`` are replaced if the path contains a sensitive parameter.
        :returns: True.
        """
        if record.name != "uvicorn.access":
            return True
        if not isinstance(record.args, tuple):
            return True
        if len(record.args) <= self.path_index:
            return True
        path = record.args[self.path_index]
        if not isinstance(path, str):
            return True
        masked_path = mask_url_query(path)
        if masked_path == path:
            return True
        args = list(record.args)
        args[self.path_index] = masked_path
        record.args = tuple(args)
        return True


class AsyncioShieldedCancelFilter(logging.Filter):
    """
    Suppress the errors that asyncio logs when a client disconnects during a request.

    Under ASGI, asgiref runs synchronous middleware and views in a worker thread, inside :func:`asyncio.shield`. When a client disconnects before the response is sent, Django's ASGI handler cancels the request's task, and the shielded future ends with :class:`asyncio.CancelledError`. The default exception handler of asyncio logs this at ERROR level, with a traceback::

        CancelledError exception in shielded future
        future: <Future finished exception=CancelledError()>

    Some Python builds report it when the future is garbage collected::

        Future exception was never retrieved
        future: <Future finished exception=CancelledError()>

    The disconnection is not an error of the application, so the filter suppresses both records. The second one is
    suppressed only if its exception is a :class:`asyncio.CancelledError`. All other records of the ``asyncio`` logger
    are emitted.

    **Example:**

    .. code-block:: python

        LOGGING = {
            "filters": {
                "asyncio_shielded_cancel": {
                    "()": "smarter.lib.logging.filters.AsyncioShieldedCancelFilter",
                },
            },
            "loggers": {
                "asyncio": {
                    "filters": ["asyncio_shielded_cancel"],
                },
            },
        }
    """

    message_prefix = "CancelledError exception in shielded future"
    """The start of the message that asyncio logs for a cancelled shielded future."""

    never_retrieved_prefix = "Future exception was never retrieved"
    """The start of the message that asyncio logs when a future with an unretrieved exception is garbage collected."""

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Return whether to emit a log record.

        **Example:**

        .. code-block:: python

            f = AsyncioShieldedCancelFilter()
            f.filter(logging.makeLogRecord({"name": "asyncio", "msg": "CancelledError exception in shielded future"}))  # False
            f.filter(logging.makeLogRecord({"name": "asyncio", "msg": "Task was destroyed but it is pending!"}))  # True

        :param record: The log record.
        :returns: False if the record reports the cancellation of a shielded future, otherwise True.
        """
        if record.name != "asyncio":
            return True
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            return True
        if message.startswith(self.message_prefix):
            return False
        if message.startswith(self.never_retrieved_prefix) and record.exc_info:
            return not isinstance(record.exc_info[1], asyncio.CancelledError)
        return True
