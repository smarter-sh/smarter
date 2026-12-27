"""
``manage.py set_debug_logging``: turn the platform's debug mode on or off.

It is the command line's way to change the Waffle switch ``ENABLE_DEBUG_MODE``, which can also be changed in the Django
admin.
"""

from django.core.management import call_command

from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.waffle import SmarterWaffleSwitches


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Turn the ``ENABLE_DEBUG_MODE`` switch on or off.

    .. code-block:: console

        python manage.py set_debug_logging --enable
        python manage.py set_debug_logging --disable

    The switch is in the database, so the running servers and workers follow it without a restart. The command also sets
    the level of every Python logger, to DEBUG or INFO, but only in its own process, which then ends.
    """

    def add_arguments(self, parser):
        """
        Add the ``--enable`` and ``--disable`` options, of which exactly one is required.

        :param parser: The command's argument parser.
        """
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--enable", action="store_true", dest="enable", help="Enable debug mode")
        group.add_argument("--disable", action="store_true", dest="disable", help="Disable debug mode")

    def handle(self, *args, **options):
        """
        Set the switch, and the log levels of this process.

        :param args: Unused.
        :param options: The parsed options: ``enable`` or ``disable``.
        """

        def set_logging_level(level):
            """
            Set the level of the root logger, of every other logger, and of their handlers, in this process.

            :param level: The level, e.g. ``logging.DEBUG``.
            """

            root = logging.getSmarterLogger()
            root.setLevel(level)
            for handler in root.handlers:
                handler.setLevel(level)

            for _, logger in logging.Logger.manager.loggerDict.items():
                if isinstance(logger, logging.Logger):
                    logger.setLevel(level)
                    for handler in getattr(logger, "handlers", []):
                        handler.setLevel(level)

        self.handle_begin()

        if options["enable"]:
            call_command("waffle_switch", SmarterWaffleSwitches.ENABLE_DEBUG_MODE, "on")
            set_logging_level(logging.DEBUG)
        elif options["disable"]:
            call_command("waffle_switch", SmarterWaffleSwitches.ENABLE_DEBUG_MODE, "off")
            set_logging_level(logging.INFO)

        self.handle_completed_success()
