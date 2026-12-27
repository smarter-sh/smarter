"""
Provides the Pydantic models that the manifests of several kinds of plugin share.

- :class:`UrlParam` and :class:`RequestHeader`: a static part of an ApiPlugin's request;
- :class:`Parameter`, with its :class:`ParameterType`: a value that the LLM gives when it calls the tool;
- :class:`TestValue`: the value of a parameter when the plugin is tested.
"""

from enum import Enum
from typing import Any, List, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.end_user import (
    USER_ID_PARAMETER,
    USER_ID_PLACEHOLDER,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.validators import SmarterValidator


class UrlParam(BaseModel):
    """One parameter of a request's query string, such as ``units=metric``."""

    key: str = Field(..., description="The name of the parameter, e.g. units.")
    value: Union[str, int, float, bool] = Field(..., description="The value of the parameter, e.g. metric.")

    @field_validator("key")
    def validate_name(cls, v):
        """
        Validate the url param's key as a clean string.

        :param v: The key.
        :returns: The key, as a string.
        :raises SmarterValueError: If it is not a clean string.
        """
        v = str(v)
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SmarterValueError("Key must be a valid cleanstring.")
        return v

    @field_validator("value")
    def validate_value(cls, v):
        """
        Validate the url param's value as a clean string.

        :param v: The value.
        :returns: The value, as a string.
        :raises SmarterValueError: If it is not a clean string.
        """
        v = str(v)
        if v == USER_ID_PLACEHOLDER:
            # Smarter replaces it with the id of the chat's signed-in user.
            return v
        if not SmarterValidator.is_valid_cleanstring(v):
            raise SmarterValueError("Value must be a valid cleanstring.")
        return v


class RequestHeader(BaseModel):
    """One HTTP header of a request, such as ``Accept: application/json``."""

    name: str = Field(..., description="The name of the header, e.g. Accept.")
    value: Union[str, int, float, bool] = Field(..., description="The value of the header, e.g. application/json.")

    @field_validator("name")
    def validate_name(cls, v):
        """
        Validate the HTTP header's name.

        :param v: The header's name.
        :returns: The name, as a string.
        :raises SmarterValueError: If it has characters that a header name can't have, or is not ASCII.
        """
        v = str(v)

        if not SmarterValidator.is_valid_http_request_header_key(v):
            raise SmarterValueError("Header name contains invalid characters or is not ASCII.")
        return v

    @field_validator("value")
    def validate_value(cls, v):
        """
        Validate the HTTP header's value.

        :param v: The header's value.
        :returns: The value, as a string.
        :raises SmarterValueError: If it has characters that a header value can't have, e.g. control characters.
        """
        v = str(v)

        if not SmarterValidator.is_valid_http_request_header_value(v):
            raise SmarterValueError("Header value contains invalid characters (e.g., control characters).")
        return v


class TestValue(BaseModel):
    """The value that a parameter takes when the query or request is tested."""

    name: str = Field(..., description="The name of the parameter.")
    value: Any = Field(..., description="The value that the parameter takes in a test.")

    @field_validator("value")
    def validate_value(cls, v) -> Optional[str]:
        """
        Convert the test value to a string, keeping None.

        :param v: The test value.
        :returns: The value as a string, or None.
        """
        if isinstance(v, str):
            return v
        if v is None:
            return v
        return str(v)


class ParameterType(str, Enum):
    """The JSON Schema data types that a parameter can have."""

    STRING = "string"
    """Text."""

    NUMBER = "number"
    """A number, a float or a double."""

    INTEGER = "integer"
    """A whole number."""

    BOOLEAN = "boolean"
    """True or false."""

    OBJECT = "object"
    """An object."""

    ARRAY = "array"
    """A list."""

    NULL = "null"
    """No value."""


class Parameter(BaseModel):
    """
    A parameter of a tool, which the LLM supplies when it calls the tool.

    This structure is
    intended to match that which is used in the OpenAPI
    function calling specification.
    It is used to define the parameters that a plugin can accept,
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

    @field_validator("name")
    def validate_name(cls, v):
        """
        Check that the parameter isn't the one that Smarter itself supplies.

        :param v: The parameter's name.
        :returns: The name.
        :raises SmarterValueError: If it is the reserved ``smarter_user_id``.
        """
        if str(v).lower() == USER_ID_PARAMETER:
            raise SmarterValueError(
                f"{USER_ID_PARAMETER} is reserved: Smarter supplies the signed-in user's id wherever the manifest says "
                f"{USER_ID_PLACEHOLDER}. Remove it from parameters, so that the LLM is never asked for it."
            )
        return v

    @field_validator("default")
    def validate_default(cls, v):
        """
        Convert the default value to a string, keeping None.

        :param v: The default value.
        :returns: The value as a string, or None.
        """
        return str(v) if v is not None else v

    @model_validator(mode="after")
    def validate_enum_and_default(self):
        """
        Check that the default value, if there is one, is one of the enum's values, if there are any.

        :returns: The parameter.
        :raises SmarterValueError: If the default is not one of the enum's values.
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
