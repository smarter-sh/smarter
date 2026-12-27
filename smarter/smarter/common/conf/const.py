"""Constants of the configuration, some of which are read from the environment."""

import os
import re
from collections.abc import Mapping

from dotenv import load_dotenv

from smarter.common.const import SMARTER_LOCAL_PORT
from smarter.common.helpers.console_helpers import SmarterFormattedText

THE_EMPTY_SET = [None, "", "NULL", "None", "none", "null"]

DEFAULT_MISSING_VALUE = "SET-ME-PLEASE"
"""The placeholder of a required value in ``.env.example``."""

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
"""The hosts of a local development environment."""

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
"""Whether a ``.env`` file was found and loaded."""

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
