"""
Formatting of log messages with ANSI colors.

This module doesn't import Django, so that modules that are loaded before Django is set up, such as
:mod:`smarter.common.conf.settings`, can use it. :mod:`smarter.lib.logging` re-exports :class:`SmarterFormattedText`.
"""

from typing import Union

from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class SmarterFormattedText:
    """
    ANSI color codes, and methods that format text, JSON and banners with them.

    .. code-block:: python

        SmarterFormattedText.text("NOT_READY", SmarterFormattedText.DARK_RED)
    """

    BRIGHT_GREEN = "\033[92m"
    REGULAR_GREEN = "\033[32m"
    DARK_RED = "\033[31m"
    BOLD_DARK_BLUE = "\033[1;34m"
    DEFAULT = "\033[1;31m"
    """Bold dark red, the color of the logger name at the start of each log message."""
    RESET = "\033[0m"

    @classmethod
    def text(cls, text: str, color_code: str = DEFAULT) -> str:
        """
        Color a string.

        :param text: The text.
        :param color_code: The ANSI color code, e.g. :attr:`DARK_RED`.
        :returns: The text between the color code and :attr:`RESET`.
        """
        return f"{color_code}{text}{cls.RESET}"

    @classmethod
    def json(cls, json_obj: Union[SmarterDictType, list]) -> str:
        """
        Serialize a value as JSON, in green.

        :param json_obj: The dict or list.
        :returns: The JSON between :attr:`REGULAR_GREEN` and :attr:`RESET`.
        """
        return cls.text(json.dumps(json_obj, cls=json.SmarterJSONEncoder), cls.REGULAR_GREEN)

    @classmethod
    def banner(cls, title: str, *lines: str, color_code: str = DEFAULT) -> str:
        """
        Format a multi-line banner, e.g. for a missing setting.

        .. code-block:: python

            logger.error(SmarterFormattedText.banner("SMTP is not configured.", "Set SMARTER_SUBSYSTEM_SMTP_USERNAME in .env."))

        :param title: The first line.
        :param lines: Further lines, e.g. instructions.
        :param color_code: The ANSI color code.
        :returns: The banner, which begins with a newline and is enclosed in horizontal rules.
        """
        rule = "=" * 80
        body = "\n".join([title, *lines])
        return cls.text(f"\n{rule}\n{body}\n{rule}", color_code)
