"""
Write the log records of an individual job to a file of its own.

The log of the platform contains the messages of all requests and tasks. If a long-running job needs a log that can be
read or sent separately, add a :class:`StreamingFileHandler` to its logger. No part of the platform currently does so.
"""

# The standard library's logging, not smarter.lib.logging: this module is imported while the
# smarter.lib.logging package is still initializing, so importing the package here would be circular.
import logging
import os
import tempfile

from .formatters import SmarterFormatter


class StreamingFileHandler(logging.Handler):
    """
    Write log records to a file that belongs to one job.

    The file is ``logs/<job_id>.log`` in the system's temporary directory. Each record is appended, and flushed, as it
    is emitted.

    **Example:**

    .. code-block:: python

        from smarter.lib import logging

        logger = logging.getSmarterLogger("my_job_logger")
        logger.addHandler(logging.StreamingFileHandler(job_id="my-job-123"))
        logger.warning("This message is written to my-job-123.log.")

    :param job_id: The identifier of the job, which names the log file.
    """

    def __init__(self, job_id: str):
        super().__init__()
        self.setFormatter(SmarterFormatter())
        log_dir = os.path.join(tempfile.gettempdir(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        self.path = os.path.join(log_dir, f"{job_id}.log")
        """The full path to the log file where records are written."""

    def emit(self, record: logging.LogRecord) -> None:
        """
        Format a log record and append it to the log file.

        The file is created if it doesn't exist, and is encoded in UTF-8.

        :param record: The log record.
        """
        log_entry = self.format(record)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(log_entry + "\n")
            f.flush()


__all__ = [
    "StreamingFileHandler",
]
