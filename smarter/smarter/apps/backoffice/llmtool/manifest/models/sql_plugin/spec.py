"""
Provides the Pydantic models of the ``spec`` section of a SqlPlugin manifest.

It names a SqlConnection, which has the database's address and credentials, and gives the SQL statement to run through
it, with the parameters that the LLM supplies.
"""

import os
import re
from typing import ClassVar, List, Literal, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.end_user import USER_ID_PLACEHOLDER
from smarter.apps.backoffice.llmtool.manifest.models.common import Parameter, TestValue
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.core.manifest.models import SmarterBasePydanticModel
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``SqlPlugin.spec``."""


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


WRITE_STATEMENTS = ("INSERT", "UPDATE", "DELETE", "REPLACE")
"""The statements that change rows, which a plugin runs only with ``access: write``."""


class SqlData(SmarterBasePydanticModel):
    """The SQL statement that a SqlPlugin runs, and the parameters that the LLM supplies for it."""

    sqlQuery: str = Field(
        ...,
        description=(
            "The SQL statement that the plugin runs when the LLM calls it. {name} stands for the value of a "
            "parameter, and {smarter_user_id} for the id of the chat's signed-in user, which Smarter supplies. A "
            "plugin that uses {smarter_user_id} is offered to the LLM only in authenticated sessions."
        ),
    )
    access: Literal["read", "write"] = Field(
        default="read",
        description=(
            "Whether the query reads rows (read) or changes them (write). A write is one INSERT, UPDATE, DELETE or "
            "REPLACE statement. The LLM is told how many rows it changed, or why it failed."
        ),
    )
    parameters: Optional[List[Parameter]] = Field(
        default=None,
        description=(
            "The values that the LLM supplies for the statement. Example: [{'name': 'unit', 'type': 'string', "
            "'enum': ['Celsius', 'Fahrenheit'], 'description': 'The unit of the temperature.'}]."
        ),
    )
    testValues: Optional[List[TestValue]] = Field(
        default=None,
        description="The value that each parameter takes in a test. Example: [{'name': 'product_id', 'value': 1234}].",
    )
    limit: Optional[int] = Field(
        default=100,
        gt=0,
        description="The largest number of rows to return to the LLM.",
    )

    @field_validator("sqlQuery")
    def validate_user_id_is_not_quoted(cls, v):
        """
        Check that no string of the query contains ``{smarter_user_id}``, which Smarter replaces with a quoted string.

        :param v: The query.
        :returns: The query.
        :raises SAMValidationError: If one does.
        """
        # '[^']*' means "a quote, anything but quotes, and a quote": a string of the query.
        for text in re.findall(r"'[^']*'", v):
            if USER_ID_PLACEHOLDER in text:
                raise SAMValidationError(
                    f"sqlQuery: write {USER_ID_PLACEHOLDER} without quotes around it. Smarter adds them."
                )
        return v

    @model_validator(mode="after")
    def validate_access(self):
        """
        Check that the query does what ``access`` says, so that nobody deploys a plugin that changes data unknowingly.

        :returns: The model.
        :raises SAMValidationError: If a write is declared a read, or the other way around.
        """
        # \s*(\w+) means "any spaces, then a word". group(1) is the word: the query's first.
        match = re.match(r"\s*(\w+)", self.sqlQuery)
        statement = match.group(1).upper() if match else ""
        changes_rows = statement in WRITE_STATEMENTS
        if changes_rows and self.access == "read":
            raise SAMValidationError(f"sqlQuery: {statement} changes the database, so say so with access: write.")
        if self.access == "write" and not changes_rows:
            raise SAMValidationError(f"sqlQuery: with access: write, it must begin with {', '.join(WRITE_STATEMENTS)}.")
        return self


class SAMSqlPluginSpec(SAMPluginCommonSpec):
    """The ``spec`` of a SqlPlugin manifest: the SqlConnection to use, and the statement to run."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    connection: str = Field(
        ...,
        description="The name of the SqlConnection through which the statement is run.",
    )

    sqlData: SqlData = Field(
        ..., description="The SQL statement to run, and the parameters that the LLM supplies for it."
    )

    @model_validator(mode="after")
    def validate_connection(self):
        """
        Check that the SqlConnection's name has no illegal characters.

        Whether there is such a SqlConnection is checked when the plugin is saved.

        :returns: The data.
        :raises SAMValidationError: If it has.
        """
        v = self.connection
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SAMValidationError(f"connection '{v}' must be a valid cleanstring with no illegal characters.")
        return self
