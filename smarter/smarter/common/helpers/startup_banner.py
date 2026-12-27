"""
The banner that the web server prints when it starts.

The banner shows the Smarter logo and the main configuration of the process: its version, host, environment and url, and
its database, cache, session store and Celery broker, with their passwords masked. :mod:`smarter.asgi` calls
:func:`print_startup_banner`, which prints it once per server.
"""

import os
import platform
import socket
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from smarter.lib import logging

from .processes import is_first_worker

logger = logging.getSmarterLogger(__name__)

ESC = "\033["
"""The beginning of an ANSI escape sequence, to which the code of a color or style is appended."""

RESET = f"{ESC}0m"
"""The ANSI code that restores the default style of the terminal."""

BOLD = f"{ESC}1m"
"""The ANSI code for bold text, in which the title is printed."""

GRAY = f"{ESC}38;5;245m"
"""The ANSI code of the labels' color."""

WHITE = f"{ESC}38;5;255m"
"""The ANSI code of the title's color."""

LOGO_GRADIENT = (202, 208, 214, 220)
"""The 256-color codes of the logo's orange-to-yellow gradient, from left to right."""

LOGO = (
    "  ▄████████▄▄        ▄▄████████▄  ",
    "▄███▀▀▀▀▀▀████▄    ▄████▀▀▀▀▀▀███▄",
    "██▀         ▀███▄▄███▀         ▀██",
    "██            ██████            ██",
    "██▄         ▄███▀▀███▄         ▄██",
    "▀███▄▄▄▄▄▄████▀    ▀████▄▄▄▄▄▄███▀",
    "  ▀████████▀▀        ▀▀████████▀  ",
)
"""The Smarter logo, an infinity symbol, in half-block characters."""

LOGO_WIDTH = len(LOGO[0])
"""The number of columns of :data:`LOGO`."""

WORDMARK = "S  M  A  R  T  E  R".center(LOGO_WIDTH)
"""The name below the logo, centered."""

GUTTER = "   "
"""The space between the logo and the configuration."""

UNKNOWN = "unknown"
"""The text that replaces a value that can't be determined."""


def mask_url(url: str | None) -> str:
    """
    Mask the password in a url.

    :param url: The url, e.g. ``redis://:secret@smarter-redis:6379/1``.
    :returns: The url, e.g. ``redis://:**@smarter-redis:6379/1``, or ``unknown`` if it is empty.
    """
    if not url:
        return UNKNOWN
    parts = urlsplit(url)
    if parts.password is None:
        return url
    userinfo = f"{parts.username or ''}:**"
    host = parts.hostname or ""
    netloc = f"{userinfo}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _safe(getter: Callable[[], object]) -> str:
    """
    Call a function, and return its result as a string.

    An invalid setting must not prevent the server from starting, so exceptions are ignored.

    :param getter: The function.
    :returns: The result, or ``unknown`` if it is empty or the function raises an exception.
    """
    try:
        value = getter()
    except Exception:  # pylint: disable=broad-exception-caught
        return UNKNOWN
    return UNKNOWN if value in (None, "") else str(value)


def platform_summary() -> str:
    """
    Return the operating system, distribution and architecture.

    The distribution comes from ``/etc/os-release``, and is omitted if the file doesn't exist, e.g. on macOS.

    :returns: The summary, e.g. ``linux  ·  amzn 2023  ·  x86_64``.
    """
    parts = [platform.system().lower()]
    try:
        release = platform.freedesktop_os_release()
    except OSError:
        release = {}
    distro = " ".join(v for v in (release.get("ID", ""), release.get("VERSION_ID", "")) if v)
    if distro:
        parts.append(distro)
    parts.append(platform.machine())
    return "  ·  ".join(part for part in parts if part)


def _database_url() -> str:
    """
    Return the url of the default database, without a password.

    :returns: The url, e.g. ``mysql://smarter@smarter-mariadb:3306/smarter``.
    """
    from django.conf import settings  # pylint: disable=import-outside-toplevel

    db = settings.DATABASES["default"]
    # ENGINE is a dotted path. str() because mypy, inside the settings' import cycle, types the
    # values of DATABASES["default"] from their dict literal, as Collection[str].
    engine = str(db["ENGINE"])
    vendor = engine.rsplit(".", 1)[-1]
    port = f":{db['PORT']}" if db.get("PORT") else ""
    return f"{vendor}://{db.get('USER', '')}@{db.get('HOST', '')}{port}/{db.get('NAME', '')}"


def _pydantic_version() -> str:
    """
    Return the version of Pydantic.

    The import is deferred so that it can't prevent the module from loading.

    :returns: The version, e.g. ``2.14.3``.
    """
    import pydantic  # pylint: disable=import-outside-toplevel

    return pydantic.VERSION


def _drf_version() -> str:
    """
    Return the version of Django REST Framework.

    The import is deferred because it requires that Django is set up.

    :returns: The version, e.g. ``3.16.1``.
    """
    import rest_framework  # pylint: disable=import-outside-toplevel

    return rest_framework.VERSION


def runtime_summary() -> str:
    """
    Return the versions of Python, Django, Django REST Framework and Pydantic.

    :returns: The summary, e.g. ``python 3.14.10  ·  django 6.0.10  ·  drf 3.16.1  ·  pydantic 2.14.3``.
    """
    from smarter.common.conf import (  # pylint: disable=import-outside-toplevel
        smarter_settings,
    )

    python = _safe(platform.python_version)
    django = _safe(lambda: smarter_settings.django_version)
    drf = _safe(_drf_version)
    pydantic = _safe(_pydantic_version)
    summary = f"python {python}  ·  django {django}  ·  drf {drf}  ·  pydantic {pydantic}"
    return summary


def banner_facts() -> list[tuple[str, str]]:
    """
    Return the configuration that the banner shows.

    :returns: Pairs of a label and a value, in display order.
    """
    from django.conf import settings  # pylint: disable=import-outside-toplevel

    from smarter.common.conf import (  # pylint: disable=import-outside-toplevel
        smarter_settings,
    )

    return [
        ("environment", _safe(lambda: smarter_settings.environment)),
        ("url", _safe(lambda: smarter_settings.environment_url)),
        ("database", _safe(_database_url)),
        ("cache", mask_url(_safe(lambda: settings.CACHES["default"]["LOCATION"]))),
        ("sessions", mask_url(_safe(lambda: settings.CACHES[settings.SESSION_CACHE_ALIAS]["LOCATION"]))),
        ("broker", mask_url(_safe(lambda: settings.CELERY_BROKER_URL))),
        ("log level", _safe(lambda: smarter_settings.log_level_name)),
        ("debug", "ON" if getattr(settings, "DEBUG", False) else "OFF"),
        ("runtime", runtime_summary()),
    ]


def _color_logo_line(line: str) -> str:
    """
    Apply the logo's color gradient to one of its lines.

    :param line: A line of :data:`LOGO`.
    :returns: The line with ANSI color codes.
    """
    out = []
    current = None
    for column, char in enumerate(line):
        shade = LOGO_GRADIENT[column * len(LOGO_GRADIENT) // LOGO_WIDTH]
        if char != " " and shade != current:
            out.append(f"{ESC}38;5;{shade}m")
            current = shade
        out.append(char)
    out.append(RESET)
    return "".join(out)


def startup_banner(color: bool = True) -> str:
    """
    Return the startup banner, with the logo on the left and the configuration on the right.

    :param color: Whether to include ANSI color codes.
    :returns: The banner, which begins and ends with a newline.
    """
    from smarter.common.conf import (  # pylint: disable=import-outside-toplevel
        smarter_settings,
    )

    facts = banner_facts()
    label_width = max(len(label) for label, _ in facts)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    title = f"smarter@{_safe(socket.gethostname)} v{_safe(lambda: smarter_settings.version)}"
    if color:
        right = [
            f"{BOLD}{WHITE}{title}{RESET}",
            f"{GRAY}{_safe(platform_summary)}  {now}{RESET}",
            "",
        ]
        right += [f"{GRAY}{label.ljust(label_width)}{RESET}  {value}" for label, value in facts]
        left = [_color_logo_line(line) for line in LOGO] + ["", f"{GRAY}{WORDMARK}{RESET}"]
    else:
        right = [title, f"{_safe(platform_summary)}  {now}", ""]
        right += [f"{label.ljust(label_width)}  {value}" for label, value in facts]
        left = list(LOGO) + ["", WORDMARK]

    # The logo sits a line lower than the title, so that it is centered on the text.
    left = [""] + left
    blank = " " * LOGO_WIDTH
    rows = max(len(left), len(right))
    lines = []
    for i in range(rows):
        logo_part = left[i] if i < len(left) and left[i] else blank
        text_part = right[i] if i < len(right) else ""
        lines.append(f" {logo_part}{GUTTER}{text_part}".rstrip())
    return "\n" + "\n".join(lines) + "\n"


def print_startup_banner() -> None:
    """
    Print the startup banner to stdout, once per server.

    The banner has no colors if the ``NO_COLOR`` environment variable is set (see https://no-color.org). Exceptions are
    logged and not raised, so that the banner can't prevent the server from starting.
    """
    try:
        if not is_first_worker("startup-banner"):
            return
        sys.stdout.write(startup_banner(color=not os.environ.get("NO_COLOR")))
        sys.stdout.flush()
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.warning("could not print the startup banner: %s", e)


__all__ = ["mask_url", "platform_summary", "banner_facts", "startup_banner", "print_startup_banner"]
