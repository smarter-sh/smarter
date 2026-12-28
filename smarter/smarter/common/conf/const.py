"""
Define the constants that the configuration needs before the settings are created.

They determine when a value is considered empty, which hosts belong to local development, and which paths the middleware
must not block. When this module is imported, it also loads the ``.env`` file into the environment of the process, so
that the settings can read it. If the process has no configuration at all, it prints a warning that refers to
``.env.example``.
"""

import os
import re
from collections.abc import Mapping

from dotenv import load_dotenv

from smarter.common.const import SMARTER_LOCAL_PORT
from smarter.common.helpers.console_helpers import SmarterFormattedText

THE_EMPTY_SET = [None, "", "NULL", "None", "none", "null"]
"""
The values that represent the absence of a value.

An environment variable is always text, so an unset value can arrive as ``None`` or ``null``, e.g. from a Helm chart or
a shell script. The validators replace all of these with the default of the setting. Placeholders are detected by
:func:`~smarter.common.conf.env.is_missing_value`.
"""

DEFAULT_MISSING_VALUE = "SET-ME-PLEASE"
"""
The placeholder in ``.env.example`` for a value that the operator must provide.

A setting that still contains it is treated as unset. See :func:`~smarter.common.conf.env.is_missing_value`.
"""

LOCAL_HOSTS = [
    "localhost",
    "127.0.0.1",
    f"localhost:{SMARTER_LOCAL_PORT}",
    f"127.0.0.1:{SMARTER_LOCAL_PORT}",
    # the React dev server of smarter-console.
    "localhost:5173",
    # the host of Django's test client.
    "testserver",
]
"""
The hosts, with and without a port, at which the platform is accessible in local development.

Django accepts requests for these hosts in addition to those for the platform's domain.
"""

SENSITIVE_FILES_AMNESTY_PATTERNS = (
    re.compile(r"^/$", re.IGNORECASE),
    re.compile(r"^/static(/.*)?$", re.IGNORECASE),
    re.compile(r"^/api/v\d+(\.\d+)?/.+", re.IGNORECASE),
    re.compile(r"^/api/web/.+", re.IGNORECASE),
    re.compile(r"^/dashboard(/.*)?$", re.IGNORECASE),
    re.compile(r"^/docs/manifest(/.*)?$", re.IGNORECASE),
    re.compile(r"^/docs/json-schema(/.*)?$", re.IGNORECASE),
    re.compile(r"^/config/?$", re.IGNORECASE),
    re.compile(r"^/login/?$", re.IGNORECASE),
    re.compile(r"^/admin/?$", re.IGNORECASE),
)
"""
The paths that the sensitive files middleware never blocks.

They are the home page, static files, the apis, the dashboard, the manifest and JSON Schema documentation, the
``/config/`` endpoint of an LLMClient, the sign-in page and the admin.
"""
DOT_ENV_LOADED = load_dotenv()
"""
Whether a ``.env`` file was found and loaded into the environment.

It is usually True in local development and False in a container. A variable that is already set takes precedence over
the one in the file.
"""

SERVICE_TYPE = str(os.environ.get("SERVICE_TYPE")).lower() if os.environ.get("SERVICE_TYPE") else None
"""
The value of the ``SERVICE_TYPE`` environment variable in lower case, without validation.

Use ``smarter_settings.service_type`` for the validated value. See
:class:`smarter.common.const.SmarterKubernetesPodKinds`.
"""

ENVIRONMENT_VARIABLE = "SMARTER_ENVIRONMENT"
"""The environment variable that is set in every supported deployment: by ``.env``, docker-compose and the Helm chart."""


def dotenv_is_missing(dotenv_loaded: bool, environ: Mapping[str, str]) -> bool:
    """
    Return whether the process has no configuration, neither from a ``.env`` file nor from environment variables.

    The absence of a ``.env`` file isn't an error by itself. In a container, docker-compose or the Helm chart sets the
    environment variables, including :data:`ENVIRONMENT_VARIABLE`.

    :param dotenv_loaded: Whether a ``.env`` file was loaded.
    :param environ: The environment of the process.
    :returns: True if no ``.env`` file was loaded and :data:`ENVIRONMENT_VARIABLE` isn't set.
    """
    if dotenv_loaded:
        return False
    is_missing = ENVIRONMENT_VARIABLE not in environ
    return is_missing


__all__ = [
    "DEFAULT_MISSING_VALUE",
    "DOT_ENV_LOADED",
    "ENVIRONMENT_VARIABLE",
    "LOCAL_HOSTS",
    "SENSITIVE_FILES_AMNESTY_PATTERNS",
    "SERVICE_TYPE",
    "THE_EMPTY_SET",
    "dotenv_is_missing",
]

if dotenv_is_missing(DOT_ENV_LOADED, os.environ):
    print(
        SmarterFormattedText.text(
            "\n"
            + "=" * 80
            + "\n[WARNING] .env file was NOT loaded! Environment variables may be missing.\n"
            + "Look for .env.example in the project root and follow the instructions that begin at the top of the file.\n"
            + "Settings values that are required (there are many) will be noted in this file.\n"
            + "=" * 80
            + "\n",
            SmarterFormattedText.DARK_RED,
        )
    )
