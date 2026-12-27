"""
Pydantic models of an API request's parameters, query string and headers, and of the values that test them.

The manifests of SqlPlugins and ApiPlugins use the models of the same names in
:mod:`smarter.apps.backoffice.llmtool.manifest.models.common`. No code of the platform imports the ones in this module.
"""

from enum import Enum
from typing import Any, List, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.validators import SmarterValidator


class UrlParam(BaseModel):
    """
    One parameter of a request's query string, such as ``units=metric``.

    Both parts are converted to text, and rejected unless they are clean strings. See
    :meth:`~smarter.lib.django.validators.SmarterValidator.validate_clean_string`.
    """

    key: str = Field(..., description="The name of the parameter, e.g. units.")
    value: Union[str, int, float, bool] = Field(..., description="The value of the parameter, e.g. metric.")

    @field_validator("key")
    def validate_name(cls, v):
        """
        Convert the url param key to a string and validate that it is a clean string.

        :param v: The key.
        :returns: The key, as a string.
        :raises SmarterValueError: if the key is not a clean string.
        """
        v = str(v)
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SmarterValueError("Key must be a valid cleanstring.")
        return v

    @field_validator("value")
    def validate_value(cls, v):
        """
        Convert the url param value to a string and validate that it is a clean string.

        :param v: The value.
        :returns: The value, as a string.
        :raises SmarterValueError: if the value is not a clean string.
        """
        v = str(v)
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SmarterValueError("Value must be a valid cleanstring.")
        return v


class RequestHeader(BaseModel):
    """
    One HTTP header of a request, such as ``Accept: application/json``.

    The name and the value are checked, so that a header can't contain a line break that would add another header.
    """

    name: str = Field(..., description="The name of the header, e.g. Accept.")
    value: Union[str, int, float, bool] = Field(..., description="The value of the header, e.g. application/json.")

    @field_validator("name")
    def validate_name(cls, v):
        """
        Convert the header name to a string and validate it as an HTTP header name.

        :param v: The header name.
        :returns: The header name, as a string.
        :raises SmarterValueError: if it has invalid characters or is not ASCII.
        """
        v = str(v)

        if not SmarterValidator.is_valid_http_request_header_key(v):
            raise SmarterValueError("Header name contains invalid characters or is not ASCII.")
        return v

    @field_validator("value")
    def validate_value(cls, v):
        """
        Convert the header value to a string and validate it as an HTTP header value.

        :param v: The header value.
        :returns: The header value, as a string.
        :raises SmarterValueError: if it has invalid characters, e.g. control characters.
        """
        v = str(v)

        if not SmarterValidator.is_valid_http_request_header_value(v):
            raise SmarterValueError("Header value contains invalid characters (e.g., control characters).")
        return v


class TestValue(BaseModel):
    """
    The value that a parameter takes when the query or request is tested.

    The value is converted to text, since it is inserted into the text of a query or a url.
    """

    name: str = Field(..., description="The name of the parameter.")
    value: Any = Field(..., description="The value that the parameter takes in a test.")

    @field_validator("value")
    def validate_value(cls, v) -> Optional[str]:
        """
        Convert the test value to a string, leaving strings and None unchanged.

        :param v: The test value.
        :returns: The value as a string, or None if it is None.
        """
        if isinstance(v, str):
            return v
        if v is None:
            return v
        return str(v)


class ParameterType(str, Enum):
    """
    The JSON Schema data types that a parameter can have.

    The LLM is told the type of each parameter, so that it supplies a value of that type.
    """

    STRING = "string"
    """Text."""

    NUMBER = "number"  # Used for both float and double
    """A number with or without a decimal part."""

    INTEGER = "integer"
    """A whole number."""

    BOOLEAN = "boolean"
    """True or false."""

    OBJECT = "object"
    """A JSON object, i.e. named values."""

    ARRAY = "array"
    """A list of values."""

    NULL = "null"
    """No value."""


class Parameter(BaseModel):
    """
    A parameter of a tool, which the LLM supplies when it calls the tool.

    This structure is
    intended to match that which is used in the OpenAPI
    function calling specification.
    It is used to define the parameters that a connection can accept,
    and also for creating the function calling prompt api.
    """

    class Config:
        use_enum_values = True

    name: str = Field(..., description="The name of the parameter, e.g. city.")
    type: ParameterType = Field(
        ...,
        description="The JSON Schema data type of the parameter: string, number, integer, boolean, object, array or null.",
    )
    description: Optional[str] = Field(
        default=None, description="What the parameter means. The LLM reads it to decide which value to pass."
    )
    required: bool = Field(default=False, description="Whether the LLM must supply a value. Defaults to false.")
    enum: Optional[List[str]] = Field(
        default=None,
        description="The only values that the parameter accepts. Example: ['Celsius', 'Fahrenheit'].",
    )
    default: Any = Field(None, description="The value that is used when the LLM supplies none.")

    @field_validator("default")
    def validate_default(cls, v):
        """
        Convert the default value to a string, leaving None unchanged.

        :param v: The default value.
        :returns: The value as a string, or None if it is None.
        """
        return str(v) if v is not None else v

    @model_validator(mode="after")
    def validate_enum_and_default(self):
        """
        Validate that the default value, when both it and ``enum`` are set, is one of the enum values.

        :returns: This parameter, unchanged.
        :raises SmarterValueError: if the default is not in ``enum``.
        """
        if self.default is None:
            return self
        if self.enum is None:
            return self
        # pylint: disable=E1135
        if self.default not in self.enum:
            raise SmarterValueError(
                f"The default value '{self.default}' must be one of the allowed enum values: {self.enum}"
            )
        return self
