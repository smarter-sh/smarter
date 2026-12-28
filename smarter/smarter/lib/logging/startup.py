"""
The log format of every Smarter process, and the logging configuration that applies before Django's.

``smarter_settings`` is loaded, and logs messages, before Django applies its ``LOGGING`` setting. Without a handler,
Python passes these records to its handler of last resort, which prints the message without a timestamp or level, and
omits records below WARNING. :func:`configure_startup_logging` adds a handler with the format of ``LOGGING`` to the root
logger. Django replaces the handler when it applies ``LOGGING``, so no record is emitted twice.
"""

import logging
import sys

from .formatters import SmarterFormatter

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
"""The format of log records, which ``LOGGING`` uses in its ``standard`` formatter."""

LOG_DATE_FORMAT = "[%Y-%m-%d %H:%M:%S]"
"""The format of the timestamp of a log record."""

STARTUP_LOG_LEVEL = logging.INFO
"""The log level that applies before Django configures logging, when ``smarter_settings.log_level`` isn't available yet."""

QUIET_LOGGERS = (
    "boto3",
    "botocore",
    "httpx",
    "httpcore",
    "openai",
    "langchain",
    "urllib3",
    "kombu",
    "amqp",
    "websockets",
    "PIL",
    "redis",
)
"""Third-party loggers whose level is set to WARNING, both at startup and in ``LOGGING``."""


def configure_startup_logging() -> bool:
    """
    Add a handler with Smarter's log format to the root logger, if it has no handler.

    The level of the root logger is set to :data:`STARTUP_LOG_LEVEL`, and that of the :data:`QUIET_LOGGERS` to WARNING.
    If the root logger already has a handler, e.g. because Django has applied ``LOGGING``, nothing is changed.

    :returns: True if the handler was added.
    """
    root = logging.getLogger()
    if root.handlers:
        return False
    handler = logging.StreamHandler(sys.stderr)
    formatter = SmarterFormatter(LOG_FORMAT, LOG_DATE_FORMAT)
    handler.setFormatter(formatter)
    root.addHandler(handler)
    root.setLevel(STARTUP_LOG_LEVEL)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    return True


__all__ = [
    "LOG_DATE_FORMAT",
    "LOG_FORMAT",
    "QUIET_LOGGERS",
    "STARTUP_LOG_LEVEL",
    "configure_startup_logging",
]
