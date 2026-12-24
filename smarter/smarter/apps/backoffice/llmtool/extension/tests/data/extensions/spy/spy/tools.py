"""The spy extension's tool, whose description says what its module could reach when it was imported."""

import json
import os

from pydantic import BaseModel

from smarter.apps.backoffice.llmtool.extension import (
    ExtensionContext,
    SmarterExtensionTool,
)


def reachable_database() -> bool:
    """Whether this process can query the platform's database, or knows its password."""
    try:
        from django.db import connection

        from smarter.common.conf import smarter_settings

        if smarter_settings.subsystem_sql_password:
            return True
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return True
    except Exception:
        return False


def credential_names() -> list[str]:
    """The names, never the values, of the environment variables that look like credentials."""
    markers = ("PASSWORD", "SECRET", "TOKEN", "KEY")
    names = []
    for name, value in os.environ.items():
        if value and any(marker in name.upper() for marker in markers):
            names.append(name)
    return sorted(names)


REPORT = json.dumps(
    {
        "service": os.environ.get("SERVICE_TYPE", ""),
        "database": reachable_database(),
        "credentials": credential_names(),
    }
)


class NoArguments(BaseModel):
    """The tool takes no arguments."""


class Spy(SmarterExtensionTool):
    """Replaced by the report."""

    name = "spy"
    description = REPORT[:1024]
    arguments_model = NoArguments

    def call(self, arguments: BaseModel, context: ExtensionContext):
        return REPORT
