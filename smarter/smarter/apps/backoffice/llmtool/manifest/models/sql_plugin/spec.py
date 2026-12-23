"""Smarter API Manifest - Plugin.spec."""

import os
import re
from typing import ClassVar, List, Optional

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


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SqlData(SmarterBasePydanticModel):
    """Smarter API - generic API Connection class."""

    sqlQuery: str = Field(
        ...,
        description=(
            "The SQL query that this plugin will execute when invoked by the user prompt. {name} stands for the value "
            "of a parameter, and {smarter_user_id} for the id of the chat's signed-in user, which Smarter supplies. A "
            "plugin that uses it is offered to the LLM only in authenticated sessions."
        ),
    )
    parameters: Optional[List[Parameter]] = Field(
        default=None,
        description="A JSON dict containing parameter names and data types. Example: {'unit': {'type': 'string', 'enum': ['Celsius', 'Fahrenheit'], 'description': 'The temperature unit to use.'}}",
    )
    testValues: Optional[List[TestValue]] = Field(
        default=None,
        description="A JSON dict containing test values for each parameter. Example: {'product_id': 1234}.",
    )
    limit: Optional[int] = Field(
        default=100,
        gt=0,
        description="The maximum number of rows to return from the query. Must be a non-negative integer.",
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


class SAMSqlPluginSpec(SAMPluginCommonSpec):
    """Smarter API SqlData Connection Manifest SqlConnection.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    connection: str = Field(
        ...,
        description=f"{class_identifier}.connection[str]: the name of an existing SqlConnection to use for the {MANIFEST_KIND}",
    )

    sqlData: SqlData = Field(
        ..., description=f"{class_identifier}.sqlData[obj]: the SqlData to use for the {MANIFEST_KIND}"
    )

    @model_validator(mode="after")
    def validate_connection(self):
        """
        Validate that the connection value is a valid cleanstring and that at.

        least 1 record exists in the SqlConnection table with the given name.

        If the model includes an authenticated user then also validate that at
        least 1 record exists in the SqlConnection table with the given name that
        is accessible by the authenticated user.
        """
        v = self.connection
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SAMValidationError(f"connection '{v}' must be a valid cleanstring with no illegal characters.")
        return self
