"""
The base class of the platform's ``manage.py`` commands.

Commands run in very different situations: in a terminal, in the Job that initializes the platform during a deployment,
and from other commands. :class:`SmarterCommand` ensures that they behave consistently in all of them. Each command logs
its start and its result, a failure results in a nonzero exit status, which causes the Kubernetes Job to fail, and an
unexpected error is reported in a single line instead of a stack trace.
"""

import sys
import threading
import traceback
from typing import Optional

from django.core.management.base import BaseCommand, CommandError

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class SmarterCommand(BaseCommand):
    """
    The base class of all management commands, with consistent logging and error handling.

    - :meth:`handle_begin`, :meth:`handle_completed_success` and :meth:`handle_completed_failure` log the start and the
      result of the command.
    - An unexpected exception is printed as a single line, without a stack trace (:meth:`run_from_argv`).
    - A command that is called by another command logs at DEBUG level only (:attr:`is_nested`).

    Subclasses must implement :meth:`handle`.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.management.base import SmarterCommand

        class Command(SmarterCommand):
            help = "My custom command."

            def handle(self, *args, **options):
                self.handle_begin()
                # Command logic here
                self.handle_completed_success("The command finished successfully.")
    """

    # how many SmarterCommands are running in this thread, e.g. 2 for an apply_manifest that
    # load_from_github called with call_command().
    _nesting = threading.local()

    @property
    def is_nested(self) -> bool:
        """
        Whether the command was called by another ``SmarterCommand``, e.g. with ``call_command()``.

        A nested command logs its start and success at DEBUG level only, because ``initialize_platform`` calls several
        hundred commands.

        :returns: True if the command is nested.
        """
        return getattr(SmarterCommand._nesting, "depth", 0) > 1

    def execute(self, *args, **options):
        """
        Run the command, and track the nesting depth of commands in the current thread.

        :param args: Positional arguments for ``BaseCommand.execute()``.
        :param options: Keyword arguments for ``BaseCommand.execute()``.
        :returns: The result of ``BaseCommand.execute()``.
        """
        SmarterCommand._nesting.depth = getattr(SmarterCommand._nesting, "depth", 0) + 1
        try:
            return super().execute(*args, **options)
        finally:
            SmarterCommand._nesting.depth -= 1

    def handle_begin(self):
        """
        Log the start of the command.

        A nested command logs only a DEBUG message, since the initialization of the platform runs several hundred
        ``apply_manifest`` commands.
        """
        if self.is_nested:
            logger.debug("started.")
            return
        logger.info("%s manage.py %s", "-" * 35, "-" * 34)
        logger.info("started.")

    def handle_completed_success(self, msg: Optional[str] = None):
        """
        Log the successful completion of the command.

        :param msg: The message. Defaults to ``completed successfully.``
        """
        if self.is_nested:
            logger.debug("%s", msg or "completed successfully.")
            return
        if msg:
            logger.info("%s", msg)
        else:
            logger.info("completed successfully.")
        logger.info("-" * 80)

    def handle_completed_failure(
        self,
        err: Optional[Exception] = None,
        msg: Optional[str] = None,
    ):
        """
        Log the failure of the command, and exit with status 1 if an exception is given.

        The stack trace of the current exception is also logged.

        :param err: The exception that caused the failure, if any.
        :param msg: An additional message, which is logged first.
        :raises SystemExit: With status 1, if ``err`` is given.
        """
        logger.error("-" * 80)
        if msg:
            logger.error("%s", msg)
        if err:
            logger.error("failed with error: %s", err)
        else:
            logger.error("failed.")
        if err:
            tb = traceback.format_exc()
            logger.error("%s", tb)
        logger.error("-" * 80)
        if err:
            sys.exit(1)

    def run_from_argv(self, argv):
        """
        Run the command from the command line, and print unexpected exceptions without a stack trace.

        Django prints a :class:`~django.core.management.base.CommandError` as a single line and exits with status 1.
        This method does the same for all other exceptions, and logs the stack trace at DEBUG level. The ``--traceback``
        option restores Django's behavior. Exceptions in commands that are called with ``call_command()`` aren't
        affected.

        :param argv: The command-line arguments, e.g. ``["manage.py", "create_user", "--username", "jdoe"]``.
        :raises SystemExit: With status 1, after an unexpected exception.
        """
        try:
            super().run_from_argv(argv)
        except (CommandError, SystemExit, KeyboardInterrupt):
            raise
        # pylint: disable=broad-except
        except Exception as e:
            if "--traceback" in argv:
                raise
            logger.debug("%s", traceback.format_exc())
            self.stderr.write(f"{type(e).__name__}: {e}")
            self.stderr.write("Run the command again with --traceback to see the stack trace.")
            sys.exit(1)

    def create_parser(self, prog_name, subcommand, **kwargs):
        """
        Return the argument parser of the command, with an additional ``--settings_output`` option.

        :param prog_name: The name of the program, e.g. ``manage.py``.
        :param subcommand: The name of the command.
        :param kwargs: Additional keyword arguments for Django's ``create_parser()``.
        :returns: The parser.
        """
        parser = super().create_parser(prog_name, subcommand, **kwargs)
        parser.add_argument(
            "--settings_output",
            action="store_true",
            help="Adds Django settings output at the beginning of the command console output.",
        )
        return parser

    def handle(self, *args, **options):
        """
        Execute the command.

        Subclasses must implement this method.

        :param args: The positional arguments of the command.
        :param options: The parsed options of the command.
        :raises NotImplementedError: If the subclass doesn't implement the method.
        """
        raise NotImplementedError("Subclasses must implement the handle method.")
