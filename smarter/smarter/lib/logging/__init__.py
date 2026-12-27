"""
Smarter's logging package: the standard library's :mod:`logging` api, with Smarter's loggers and handlers.

Import this package in place of the standard library's (``from smarter.lib import logging``). It re-exports the names of
:mod:`logging` that Smarter uses, and adds:

- :func:`getSmarterLogger`, which returns a logger that prefixes each message with its caller's name, and that Waffle
  switches can control.
- :class:`RedisLogHandler`, which publishes log records to Redis for the web console's log streams.
- :class:`StreamingFileHandler`, which writes the log records of one job to a file.
- :class:`SmarterFormatter`, which masks chat session keys in log messages.
- :func:`configure_startup_logging`, which configures logging until Django applies ``LOGGING``.
"""

from logging import (
    BASIC_FORMAT,
    CRITICAL,
    DEBUG,
    ERROR,
    FATAL,
    INFO,
    NOTSET,
    WARN,
    WARNING,
    BufferingFormatter,
    FileHandler,
    Filter,
    Formatter,
    Handler,
    Logger,
    LoggerAdapter,
    LogRecord,
    NullHandler,
    StreamHandler,
    addLevelName,
    basicConfig,
    captureWarnings,
    critical,
    debug,
    disable,
    error,
    exception,
    fatal,
    getHandlerByName,
    getHandlerNames,
    getLevelName,
    getLevelNamesMapping,
    getLoggerClass,
    getLogRecordFactory,
    info,
    lastResort,
    log,
    makeLogRecord,
    raiseExceptions,
    setLoggerClass,
    setLogRecordFactory,
    shutdown,
    warn,
    warning,
)

from smarter.common.helpers.console_helpers import SmarterFormattedText

from .formatters import SmarterFormatter, mask_session_keys
from .get_smarter_logger import getSmarterLogger
from .redis_log_handler import (
    GLOBAL_LOG_CHANNEL,
    RedisLogHandler,
    build_channel,
    get_user_context,
    job_id_factory,
    user_id_context,
)
from .startup import (
    LOG_DATE_FORMAT,
    LOG_FORMAT,
    QUIET_LOGGERS,
    configure_startup_logging,
)
from .streaming_file_handler import StreamingFileHandler
from .utils import caller_name, formatted_caller_name
from .waffle_switched_logger import WaffleSwitchedLoggerWrapper

__all__ = [
    "SmarterFormatter",
    "mask_session_keys",
    "getSmarterLogger",
    "LOG_DATE_FORMAT",
    "LOG_FORMAT",
    "QUIET_LOGGERS",
    "configure_startup_logging",
    "get_user_context",
    "WaffleSwitchedLoggerWrapper",
    "build_channel",
    "user_id_context",
    "job_id_factory",
    "StreamingFileHandler",
    "RedisLogHandler",
    "GLOBAL_LOG_CHANNEL",
    "BASIC_FORMAT",
    "BufferingFormatter",
    "CRITICAL",
    "DEBUG",
    "ERROR",
    "FATAL",
    "FileHandler",
    "Filter",
    "Formatter",
    "caller_name",
    "formatted_caller_name",
    "Handler",
    "INFO",
    "LogRecord",
    "Logger",
    "LoggerAdapter",
    "NOTSET",
    "NullHandler",
    "StreamHandler",
    "WARN",
    "WARNING",
    "addLevelName",
    "basicConfig",
    "captureWarnings",
    "critical",
    "debug",
    "disable",
    "error",
    "SmarterFormattedText",
    "exception",
    "fatal",
    "getLevelName",
    "getLoggerClass",
    "info",
    "log",
    "makeLogRecord",
    "setLoggerClass",
    "shutdown",
    "warn",
    "warning",
    "getLogRecordFactory",
    "setLogRecordFactory",
    "lastResort",
    "raiseExceptions",
    "getLevelNamesMapping",
    "getHandlerByName",
    "getHandlerNames",
]
