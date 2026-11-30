"""
The log format of every Smarter process, and the logging that a process has before Django configures it.

``smarter_settings`` start, and log, before Django's ``LOGGING`` is applied. Without a handler, Python prints
those records with its last-resort handler: the message alone, no timestamp and no level, and nothing below
WARNING. :func:`configure_startup_logging` gives the root logger the handler and the format that ``LOGGING``
gives it, so the first lines of a pod's log look like the rest. ``LOGGING`` replaces that handler when Django
applies it, so no record is logged twice.
"""

import logging
import sys

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
"""The format of every log record, ``LOGGING``'s ``standard`` formatter."""

LOG_DATE_FORMAT = "[%Y-%m-%d %H:%M:%S]"
"""The format of a record's timestamp."""

STARTUP_LOG_LEVEL = logging.INFO
"""The level of the logging before Django's, which can't read ``smarter_settings.log_level`` before it exists."""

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
"""Third-party loggers that log only WARNING and above, before Django and in ``LOGGING``: their INFO is noise.

e.g. botocore's ``Found credentials in shared credentials file``, which Smarter's own AWS line says better.
"""


def configure_startup_logging() -> bool:
    """
    Give the root logger a handler with Smarter's format, and quiet :data:`QUIET_LOGGERS`, if nothing has configured it yet.

    It does nothing when the root logger has a handler, e.g. once Django's ``LOGGING`` is applied, or in the unit
    tests, so it never replaces a real configuration.

    :returns: True if it added the handler.
    """
    root = logging.getLogger()
    if root.handlers:
        return False
    handler = logging.StreamHandler(sys.stderr)
    formatter = logging.Formatter(LOG_FORMAT, LOG_DATE_FORMAT)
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
