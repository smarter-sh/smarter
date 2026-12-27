"""
Provides the Pydantic models of the ``spec`` section of an ApiPlugin manifest.

It names an ApiConnection, which has the api's address and credentials, and describes the request to send through it:
the endpoint, the method, the parameters, the headers and the body.
"""

import os
from typing import Any, ClassVar, List, Optional, Union

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.manifest.models.common import (
    Parameter,
    RequestHeader,
    TestValue,
    UrlParam,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.core.manifest.models import SmarterBasePydanticModel
from smarter.common.const import SmarterHttpMethods
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``ApiPlugin.spec``."""


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class ApiData(SmarterBasePydanticModel):
    """The HTTP request that an ApiPlugin sends, and the parameters that the LLM supplies for it."""

    endpoint: str = Field(
        ...,
        max_length=255,
        description=(
            "The endpoint path for the API. Example: '/v1/weather'. {name} stands for the value of a parameter. Here, "
            "and in the values of urlParams, headers and body, {smarter_user_id} stands for the id of the chat's "
            "signed-in user, which Smarter supplies. A plugin that uses it is offered to the LLM only in authenticated "
            "sessions."
        ),
    )
    method: str = Field(
        default="GET",
        description="The HTTP method of the request. Defaults to GET.",
        max_length=10,
    )
    urlParams: Optional[List[UrlParam]] = Field(
        default=None,
        description="The parameters of the request's query string. Example: [{'key': 'units', 'value': 'metric'}].",
    )
    headers: Optional[List[RequestHeader]] = Field(
        default=None,
        description="The HTTP headers of the request. Example: [{'name': 'Accept', 'value': 'application/json'}].",
    )
    body: Optional[Union[SmarterDictType, list[Any]]] = Field(
        default=None,
        description="The JSON body of the request, if it has one.",
    )
    parameters: List[Parameter] = Field(
        ...,
        min_length=1,
        description=(
            "The values that the LLM passes to the API, at least one: each one's name, data type and description. "
            "Example: [{'name': 'city', 'type': 'string', 'description': 'City name', 'required': true}]"
        ),
    )
    testValues: Optional[List[TestValue]] = Field(
        default=None,
        description=(
            "The value that each parameter takes in a test. Example: [{'name': 'city', 'value': 'San " "Francisco'}]."
        ),
    )
    limit: Optional[int] = Field(
        default=100,
        gt=1,
        description="The largest number of records to return to the LLM. Defaults to 100.",
    )

    @field_validator("endpoint")
    def validate_endpoint(cls, v):
        """
        Validate the API endpoint; if it is not valid and has no trailing slash, retry with one.

        An endpoint that is not valid, but already ends with a slash, is returned unchanged.

        :param v: The endpoint, e.g. ``/weather/``.
        :returns: The endpoint, with the trailing slash if the retry added one.
        :raises SAMValidationError: If the retry with a trailing slash is not valid either.
        """
        try:
            SmarterValidator.validate_url_endpoint(v)
        except (SAMValidationError, SmarterValueError) as e:
            if isinstance(v, str) and not v.endswith("/"):
                # Ensure trailing slash
                v = v + "/"
                try:
                    SmarterValidator.validate_url_endpoint(v)
                except (SAMValidationError, SmarterValueError):
                    raise SAMValidationError(f"Invalid endpoint: {e}") from e
        return v

    @field_validator("method")
    def validate_method(cls, v):
        """
        Validate the HTTP method, case-insensitively.

        :param v: The HTTP method, e.g. ``get``.
        :returns: The method in upper case.
        :raises SAMValidationError: If it is not one of :class:`SmarterHttpMethods`.
        """
        valid_methods = SmarterHttpMethods.all
        if v.upper() not in valid_methods:
            raise SAMValidationError(f"Invalid HTTP method: {v}. Must be one of {valid_methods}.")
        return v.upper()


class SAMApiPluginSpec(SAMPluginCommonSpec):
    """The ``spec`` of an ApiPlugin manifest: the ApiConnection to use, and the request to send."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    connection: str = Field(
        ...,
        description="The name of the ApiConnection through which the request is sent.",
    )

    apiData: ApiData = Field(..., description="The request to send, and the parameters that the LLM supplies for it.")

    @model_validator(mode="after")
    def validate_connection(self):
        """
        Check that the ApiConnection's name has no illegal characters.

        Whether there is such a ApiConnection is checked when the plugin is saved.

        :returns: The data.
        :raises SAMValidationError: If it has.
        """
        v = self.connection
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SAMValidationError(f"connection '{v}' must be a valid cleanstring with no illegal characters.")
        return self
