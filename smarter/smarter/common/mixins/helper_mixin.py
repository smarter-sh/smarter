"""A mixin with general-purpose helper methods."""

import re
from functools import cached_property
from typing import TYPE_CHECKING, Optional, Union, cast

import yaml
from django.utils.functional import classproperty

from smarter.common.exceptions import SmarterValueError
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.utils import (
    ConvertibleCaseT,
)
from smarter.common.utils import (
    bool_environment_variable as utils_bool_environment_variable,
)
from smarter.common.utils import dict_is_contained_in as utils_dict_is_contained_in
from smarter.common.utils import dict_is_subset as utils_dict_is_subset
from smarter.common.utils import (
    generate_fernet_encryption_key as utils_generate_fernet_encryption_key,
)
from smarter.common.utils import get_readonly_csv_file as utils_get_readonly_csv_file
from smarter.common.utils import get_readonly_yaml_file as utils_get_readonly_yaml_file
from smarter.common.utils import mask_string as util_mask_string
from smarter.common.utils import recursive_sort_dict as utils_recursive_sort_dict
from smarter.common.utils import rfc1034_compliant_str as utils_rfc1034_compliant_str
from smarter.common.utils import (
    rfc1034_compliant_to_snake as utils_rfc1034_compliant_to_snake,
)
from smarter.common.utils import (
    smarter_build_absolute_uri as utils_smarter_build_absolute_uri,
)
from smarter.common.utils import to_camel_case as utils_snake_to_camel
from smarter.common.utils import to_snake_case as utils_to_snake_case
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from django.http import HttpRequest
MOCK_REGEX = re.compile(r"<MagicMock|<Mock|mock\\.MagicMock|mock\\.Mock", re.IGNORECASE)

FOREVER = 60 * 60 * 24 * 365  # 1 year in seconds


class SmarterReadyState:
    """The colored labels of the ready states, for log messages."""

    READY = SmarterFormattedText.text("READY", SmarterFormattedText.BRIGHT_GREEN)
    NOT_READY = SmarterFormattedText.text("NOT_READY", SmarterFormattedText.DARK_RED)


class SmarterHelperMixin:
    """
    A mixin with general-purpose helper methods.

    Most of the methods call the function of the same name in :mod:`smarter.common.utils`.

    .. code-block:: python

        class MyClass(SmarterHelperMixin):
            pass

        MyClass().data_to_dict('{"foo": "bar"}')  # {"foo": "bar"}
    """

    def __init__(self, *args, **kwargs):
        """
        Accept any arguments, and discard them.

        The method resolution order of some subclasses ends here. Without this method, the arguments would reach
        ``object.__init__()``, which raises a ``TypeError``.
        """
        # logger.debug("%s.__init__() - initializing with args=%s, kwargs=%s", self.formatted_class_name, args, kwargs)

    @classproperty
    def formatted_class_name(cls) -> str:  # pylint: disable=no-self-argument
        """The name of the class, colored for log messages."""
        # classproperty passes the class, but type checkers can't tell, and take cls for an instance.
        return SmarterFormattedText.text(cast(type, cls).__name__)

    @cached_property
    def unformatted_class_name(self) -> str:
        """The name of the class."""
        return self.__class__.__name__

    @cached_property
    def formatted_state_ready(self) -> str:
        """The label of the ready state, colored for log messages."""
        return SmarterReadyState.READY

    @cached_property
    def formatted_state_not_ready(self) -> str:
        """The label of the not-ready state, colored for log messages."""
        return SmarterReadyState.NOT_READY

    @property
    def ready(self) -> bool:
        """Whether the object is ready for use.

        This implementation returns True, and subclasses override it.
        """
        return True

    @cached_property
    def health_check_urls(self) -> list[str]:
        """The paths of the health check endpoints."""
        return ["readiness", "healthz"]

    @cached_property
    def amnesty_urls(self) -> list[str]:
        """The paths that some of the middleware's checks don't apply to."""
        return self.health_check_urls + ["favicon.ico", "robots.txt", "sitemap.xml"]

    def deserves_amnesty(self, slug: str) -> bool:
        """
        Return whether a path contains one of the :attr:`amnesty_urls`.

        :param slug: The path.
        :returns: True if the path is exempt from the middleware's checks.
        """
        slug = slug.lower()
        return any(amnesty_url in slug for amnesty_url in self.amnesty_urls)

    def smarter_build_absolute_uri(self, request: "HttpRequest") -> Optional[str]:
        """
        Return the absolute url of a request.

        See :func:`smarter.common.utils.uri.smarter_build_absolute_uri`.

        :param request: The request.
        :returns: The url.
        """

        # not cached: a cache key of the instance would return the first request's url
        # for every later request of a long-lived instance, e.g. a middleware.
        return utils_smarter_build_absolute_uri(request)

    ###########################################################################
    # String utilities
    ###########################################################################
    def mask_string(
        self, string: Optional[str] = "", mask_char: str = "*", mask_length: int = 4, string_length: int = 8
    ) -> str:
        """
        Mask all but the last characters of a string.

        See :func:`smarter.common.utils.utils.mask_string`.

        :param string: The string.
        :param mask_char: The character that replaces the others.
        :param mask_length: The number of characters at the end that stay visible.
        :param string_length: The maximum length of the result.
        :returns: The masked string.
        """
        return util_mask_string(
            string=string, mask_char=mask_char, mask_length=mask_length, string_length=string_length  # type: ignore
        )

    def formatted_text(self, text: str, color_code: str = SmarterFormattedText.DEFAULT) -> str:
        """
        Color a string for log messages.

        :param text: The text.
        :param color_code: The ANSI color code.
        :returns: The colored text.
        """
        return SmarterFormattedText.text(text, color_code=color_code)

    def formatted_text_green(self, text: str) -> str:
        """
        Color a string bright green for log messages.

        :param text: The text.
        :returns: The colored text.
        """
        return SmarterFormattedText.text(text, color_code=SmarterFormattedText.BRIGHT_GREEN)

    def formatted_text_red(self, text: str) -> str:
        """
        Color a string dark red for log messages.

        :param text: The text.
        :returns: The colored text.
        """
        return SmarterFormattedText.text(text, color_code=SmarterFormattedText.DARK_RED)

    def formatted_text_blue(self, text: str) -> str:
        """
        Color a string bold dark blue for log messages.

        :param text: The text.
        :returns: The colored text.
        """
        return SmarterFormattedText.text(text, color_code=SmarterFormattedText.BOLD_DARK_BLUE)

    def formatted_json(self, json_obj: Union[SmarterDictType, list]) -> str:
        """
        Serialize a value as colored JSON for log messages.

        :param json_obj: The dict or list.
        :returns: The colored JSON.
        """
        return SmarterFormattedText.json(json_obj)

    def bool_environment_variable(self, var_name: str, default: bool = False) -> bool:
        """
        Return the value of an environment variable as a boolean.

        :param var_name: The name of the variable, with or without its ``SMARTER_`` prefix.
        :param default: The value if the variable isn't set.
        :returns: True if the variable is ``true``, ``1``, ``t``, ``y`` or ``yes``, in upper or lower case.
        """
        return utils_bool_environment_variable(var_name=var_name, default=default)

    def generate_fernet_encryption_key(self) -> str:
        """
        Generate a Fernet encryption key.

        :returns: The key, in URL-safe base64.
        """
        return utils_generate_fernet_encryption_key()

    ###########################################################################
    # Dictionary utilities
    ###########################################################################
    def data_to_dict(self, data: Union[SmarterDictType, str]) -> SmarterDictType:
        """
        Convert JSON or YAML text to a dictionary.

        :param data: The JSON or YAML text, or a dictionary, which is returned unchanged.
        :returns: The dictionary.
        :raises SmarterValueError: If the text is neither valid JSON nor valid YAML, or the value has another type.
        """
        if isinstance(data, dict):
            return data
        elif isinstance(data, str):
            try:
                return json.loads(data)
            except json.JSONDecodeError:
                try:
                    return yaml.safe_load(data)
                except yaml.YAMLError as yaml_error:
                    raise SmarterValueError("String data is neither valid JSON nor YAML.") from yaml_error
        else:
            raise SmarterValueError("Unsupported data type for conversion to dict.")

    def sorted_dict(self, data: SmarterDictType) -> SmarterDictType:
        """
        Return a copy of a dictionary with its keys sorted.

        Nested dictionaries aren't sorted.

        :param data: The dictionary.
        :returns: The sorted copy.
        """
        return {k: data[k] for k in sorted(data.keys())}

    def dict_is_contained_in(self, dict1: SmarterDictType, dict2: SmarterDictType) -> bool:
        """
        Return whether every key and value of a dictionary is also in another one.

        :param dict1: The dictionary whose items are looked up.
        :param dict2: The dictionary that is searched.
        :returns: True if ``dict2`` contains ``dict1``.
        """
        return utils_dict_is_contained_in(dict1=dict1, dict2=dict2)

    def dict_is_subset(self, small: SmarterDictType, big: SmarterDictType) -> bool:
        """
        Return whether a dictionary is a subset of another one, including nested dictionaries and lists.

        :param small: The dictionary whose items are looked up.
        :param big: The dictionary that is searched.
        :returns: True if ``small`` is a subset of ``big``.
        """
        return utils_dict_is_subset(small=small, big=big)

    def recursive_sort_dict(self, data: SmarterDictType) -> SmarterDictType:
        """
        Return a copy of a dictionary with its keys sorted, including those of nested dictionaries.

        :param data: The dictionary.
        :returns: The sorted copy.
        """
        return utils_recursive_sort_dict(data)

    ###########################################################################
    # File handling utilities
    ###########################################################################

    def get_readonly_csv_file(self, file_path: str):
        """
        Read a CSV file.

        :param file_path: The path of the file.
        :returns: A dictionary for each row, keyed by the column headers.
        """
        return utils_get_readonly_csv_file(file_path)

    def get_readonly_yaml_file(self, file_path: str):
        """
        Read a YAML file.

        :param file_path: The path of the file.
        :returns: The content of the file.
        """
        return utils_get_readonly_yaml_file(file_path)

    ###########################################################################
    # Case conversion utilities
    ###########################################################################

    def to_snake_case(self, data: ConvertibleCaseT, convert_values: bool = False) -> ConvertibleCaseT:
        """
        Convert a string, or the keys of a dictionary, to snake case.

        :param data: The string, dictionary or list.
        :param convert_values: Whether to also convert the string values of dictionaries and lists.
        :returns: The converted data, of the same type.
        """

        return utils_to_snake_case(data, convert_values=convert_values)

    def to_camel_case(self, data: ConvertibleCaseT, convert_values: bool = False) -> ConvertibleCaseT:
        """
        Convert a string, or the keys of a dictionary, to camel case.

        :param data: The string, dictionary or list.
        :param convert_values: Whether to also convert the string values of dictionaries and lists.
        :returns: The converted data, of the same type.
        """

        return utils_snake_to_camel(data, convert_values=convert_values)

    def rfc1034_compliant_str(self, name: str) -> str:
        """
        Convert a name to a DNS label (RFC 1034).

        :param name: The name.
        :returns: The label, in lower case, with hyphens in place of underscores.
        :raises SmarterValueError: If the name has no valid characters.
        """

        return utils_rfc1034_compliant_str(name)

    def rfc1034_compliant_to_snake(self, name: str) -> str:
        """
        Replace the hyphens in a DNS label with underscores.

        :param name: The DNS label.
        :returns: The name in snake case.
        """

        return utils_rfc1034_compliant_to_snake(name)


__all__ = [
    "SmarterHelperMixin",
]
