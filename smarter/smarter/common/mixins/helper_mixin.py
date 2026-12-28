"""
Provide the helper methods that most of Smarter's classes share.

:class:`SmarterHelperMixin` makes the functions of :mod:`smarter.common.utils` available as methods, so that a class
with many needs, such as a broker, has them without a long list of imports. It also defines three conventions that other
code relies on:

- **Readiness**: :attr:`SmarterHelperMixin.ready` states whether an object is completely initialized. Subclasses, e.g.
  ``TimestampedModel``, override it.
- **Exempt paths**: :meth:`SmarterHelperMixin.deserves_amnesty` identifies requests, such as Kubernetes' health checks,
  that Smarter's middleware passes on without its usual checks.
- **Log labels**: :class:`SmarterReadyState` and the ``formatted_*`` members color text, so that the state of a
  component is easy to find in the log.

In a module that needs a single function, import it from :mod:`smarter.common.utils` instead of inheriting the mixin.
"""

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
"""Matches the string representation of a ``unittest.mock`` object.

It isn't used in this module.
"""

FOREVER = 60 * 60 * 24 * 365  # 1 year in seconds
"""The number of seconds in a year.

It isn't used in this module.
"""


class SmarterReadyState:
    """
    Labels that report in the log whether a component is ready.

    ``READY`` is green and ``NOT_READY`` is red, so that a component that failed to start stands out among the messages
    of a startup. Each Django app logs one of them when Django loads it, e.g. ``LLMClient app is READY``.
    """

    READY = SmarterFormattedText.text("READY", SmarterFormattedText.BRIGHT_GREEN)
    """The label of an object that has finished its initialization, in bright green."""

    NOT_READY = SmarterFormattedText.text("NOT_READY", SmarterFormattedText.DARK_RED)
    """The label of an object that can't be used yet, in dark red."""


class SmarterHelperMixin:
    """
    Add general-purpose helper methods to a class.

    Most methods call the function of the same name in :mod:`smarter.common.utils`, whose documentation has the details
    and examples.

    .. code-block:: python

        class Greeter(SmarterHelperMixin):
            def greeting(self, manifest: str) -> str:
                data = self.to_snake_case(self.data_to_dict(manifest))
                return data["welcome_message"]

        Greeter().greeting("welcomeMessage: Hello")
        # "Hello"

    The mixin has no state and can be combined with any class, including Django and Pydantic models. In a class with
    several base classes, place it after those that require arguments, because its constructor discards them.
    """

    def __init__(self, *args, **kwargs):
        """
        Accept any arguments, and discard them.

        In a class with several base classes, each constructor passes its arguments on to the next one with
        ``super().__init__()``. This constructor ends the chain. Without it, the arguments would reach
        ``object.__init__()``, which raises a ``TypeError``.

        :param args: Positional arguments, which are ignored.
        :param kwargs: Keyword arguments, which are ignored.
        """
        # logger.debug("%s.__init__() - initializing with args=%s, kwargs=%s", self.formatted_class_name, args, kwargs)

    @classproperty
    def formatted_class_name(cls) -> str:  # pylint: disable=no-self-argument
        """
        The name of the class, in color, for the text of a log message.

        A message doesn't need it to identify its origin, which the logger adds itself. See :mod:`smarter.lib.logging`.
        """
        # classproperty passes the class, but type checkers can't tell, and take cls for an instance.
        return SmarterFormattedText.text(cast(type, cls).__name__)

    @cached_property
    def unformatted_class_name(self) -> str:
        """The name of the object's class, without color, e.g. for an error message or an api response."""
        return self.__class__.__name__

    @cached_property
    def formatted_state_ready(self) -> str:
        """The label ``READY`` in green.

        See :class:`SmarterReadyState`.
        """
        return SmarterReadyState.READY

    @cached_property
    def formatted_state_not_ready(self) -> str:
        """The label ``NOT_READY`` in red.

        See :class:`SmarterReadyState`.
        """
        return SmarterReadyState.NOT_READY

    @property
    def ready(self) -> bool:
        """
        Whether the object is completely initialized.

        It is always True here. A class whose initialization can be incomplete overrides it, e.g. a model that hasn't
        been saved, or a request whose user isn't known yet.
        """
        return True

    @cached_property
    def health_check_urls(self) -> list[str]:
        """
        Text that identifies the paths of the health checks.

        Kubernetes requests these paths every few seconds, to decide whether a container is alive and can receive
        traffic.
        """
        return ["readiness", "healthz"]

    @cached_property
    def amnesty_urls(self) -> list[str]:
        """
        Text that identifies the paths that :meth:`deserves_amnesty` exempts from the checks of the middleware.

        In addition to the health checks, these are the files that browsers and search engines request on their own:
        ``favicon.ico``, ``robots.txt`` and ``sitemap.xml``.
        """
        return self.health_check_urls + ["favicon.ico", "robots.txt", "sitemap.xml"]

    def deserves_amnesty(self, slug: str) -> bool:
        """
        Return whether the middleware should pass on a request without checking it.

        Blocking a health check would cause Kubernetes to restart a container that works. Logging every one of them
        would conceal other messages.

        .. code-block:: python

            SmarterHelperMixin().deserves_amnesty("/healthz/")    # True
            SmarterHelperMixin().deserves_amnesty("/api/v1/cli/")  # False

        .. caution::

            A path matches if it contains one of the :attr:`amnesty_urls` anywhere, regardless of case, so
            ``/files/healthz-report`` is also exempt. Don't use this method to decide whether a request needs
            authentication.

        :param slug: The path of the request.
        :returns: True if the path contains one of the :attr:`amnesty_urls`.
        """
        slug = slug.lower()
        return any(amnesty_url in slug for amnesty_url in self.amnesty_urls)

    def smarter_build_absolute_uri(self, request: "HttpRequest") -> Optional[str]:
        """
        Return the absolute url of a request, even if the request is incomplete.

        :param request: The request.
        :returns: The url, or a placeholder if it can't be determined. See
            :func:`~smarter.common.utils.uri.smarter_build_absolute_uri`.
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
        Mask a string, except for its last characters.

        The function that it calls is deprecated. In new code, use :func:`~smarter.common.utils.utils.mask_identifier`
        to log a value.

        :param string: The string.
        :param mask_char: The character that replaces the others.
        :param mask_length: The number of characters at the end that stay visible.
        :param string_length: The maximum length of the result, which is 8 by default, not 12 as in the function.
        :returns: The masked string. See :func:`~smarter.common.utils.utils.mask_string`.
        """
        return util_mask_string(
            string=string, mask_char=mask_char, mask_length=mask_length, string_length=string_length  # type: ignore
        )

    def formatted_text(self, text: str, color_code: str = SmarterFormattedText.DEFAULT) -> str:
        """
        Color a string for the log.

        :param text: The text.
        :param color_code: One of the colors of :class:`~smarter.common.helpers.console_helpers.SmarterFormattedText`.
            The default is the color of the origin at the beginning of each message.
        :returns: The text, enclosed in ANSI escape sequences.
        """
        return SmarterFormattedText.text(text, color_code=color_code)

    def formatted_text_green(self, text: str) -> str:
        """
        Color a string bright green, e.g. to report a success in the log.

        :param text: The text.
        :returns: The text, enclosed in ANSI escape sequences.
        """
        return SmarterFormattedText.text(text, color_code=SmarterFormattedText.BRIGHT_GREEN)

    def formatted_text_red(self, text: str) -> str:
        """
        Color a string dark red, e.g. to report a failure in the log.

        :param text: The text.
        :returns: The text, enclosed in ANSI escape sequences.
        """
        return SmarterFormattedText.text(text, color_code=SmarterFormattedText.DARK_RED)

    def formatted_text_blue(self, text: str) -> str:
        """
        Color a string bold dark blue, e.g. to emphasize it in the log.

        :param text: The text.
        :returns: The text, enclosed in ANSI escape sequences.
        """
        return SmarterFormattedText.text(text, color_code=SmarterFormattedText.BOLD_DARK_BLUE)

    def formatted_json(self, json_obj: Union[SmarterDictType, list]) -> str:
        """
        Serialize a dictionary or list as green JSON, for a DEBUG message.

        The data isn't masked. Don't pass data that contains credentials or personal data.

        :param json_obj: The dictionary or list.
        :returns: The JSON, enclosed in ANSI escape sequences.
        """
        return SmarterFormattedText.json(json_obj)

    def bool_environment_variable(self, var_name: str, default: bool = False) -> bool:
        """
        Read an environment variable that turns something on or off.

        :param var_name: The name of the variable. The prefix ``SMARTER_`` can be omitted.
        :param default: The result if the variable isn't set.
        :returns: The value. See :func:`~smarter.common.utils.utils.bool_environment_variable`.
        """
        return utils_bool_environment_variable(var_name=var_name, default=default)

    def generate_fernet_encryption_key(self) -> str:
        """
        Generate a key for symmetric encryption.

        :returns: The key. See :func:`~smarter.common.utils.utils.generate_fernet_encryption_key`.
        """
        return utils_generate_fernet_encryption_key()

    ###########################################################################
    # Dictionary utilities
    ###########################################################################
    def data_to_dict(self, data: Union[SmarterDictType, str]) -> SmarterDictType:
        """
        Convert JSON or YAML text to a dictionary.

        Use this method where a caller can provide a document in either format, or one that is already parsed. The text
        is parsed as JSON first, and as YAML if that fails.

        .. code-block:: python

            SmarterHelperMixin().data_to_dict('{"kind": "Secret"}')  # {"kind": "Secret"}
            SmarterHelperMixin().data_to_dict("kind: Secret")        # {"kind": "Secret"}

        .. caution::

            The type of the parsed document isn't checked. Text that contains only a list or a single value results in
            that list or value, and empty text results in None.

        :param data: The text, or a dictionary, which is returned unchanged.
        :returns: The parsed document.
        :raises SmarterValueError: If the text is neither valid JSON nor valid YAML, or if ``data`` is neither text nor
            a dictionary.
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
        Sort a dictionary by key, at the first level only.

        The ``to_json()`` methods of several classes use it to return their fields in a consistent order.
        :meth:`recursive_sort_dict` also sorts nested dictionaries.

        .. code-block:: python

            SmarterHelperMixin().sorted_dict({"b": {"d": 4, "c": 3}, "a": 1})
            # {"a": 1, "b": {"d": 4, "c": 3}}

        :param data: The dictionary.
        :returns: A sorted copy.
        """
        return {k: data[k] for k in sorted(data.keys())}

    def dict_is_contained_in(self, dict1: SmarterDictType, dict2: SmarterDictType) -> bool:
        """
        Return whether a dictionary contains all items of another one.

        Lists must be equal.

        :param dict1: The items to look for.
        :param dict2: The dictionary to search.
        :returns: True if ``dict2`` contains every item of ``dict1``. See
            :func:`~smarter.common.utils.dict.dict_is_contained_in`.
        """
        return utils_dict_is_contained_in(dict1=dict1, dict2=dict2)

    def dict_is_subset(self, small: SmarterDictType, big: SmarterDictType) -> bool:
        """
        Return whether a dictionary contains all items of another one.

        Lists can have additional items, or a different order.

        :param small: The items to look for.
        :param big: The dictionary to search.
        :returns: True if ``big`` contains every item of ``small``. See
            :func:`~smarter.common.utils.dict.dict_is_subset`.
        """
        return utils_dict_is_subset(small=small, big=big)

    def recursive_sort_dict(self, data: SmarterDictType) -> SmarterDictType:
        """
        Sort a dictionary by key, at every level.

        :param data: The dictionary.
        :returns: A sorted copy. See :func:`~smarter.common.utils.dict.recursive_sort_dict`.
        """
        return utils_recursive_sort_dict(data)

    ###########################################################################
    # File handling utilities
    ###########################################################################

    def get_readonly_csv_file(self, file_path: str):
        """
        Read a CSV file that has column headers in its first row.

        :param file_path: The path of the file.
        :returns: A dictionary for each row. See :func:`~smarter.common.utils.file_handlers.get_readonly_csv_file`.
        """
        return utils_get_readonly_csv_file(file_path)

    def get_readonly_yaml_file(self, file_path: str):
        """
        Read a YAML file.

        :param file_path: The path of the file.
        :returns: The content, usually a dictionary. See
            :func:`~smarter.common.utils.file_handlers.get_readonly_yaml_file`.
        """
        return utils_get_readonly_yaml_file(file_path)

    ###########################################################################
    # Case conversion utilities
    ###########################################################################

    def to_snake_case(self, data: ConvertibleCaseT, convert_values: bool = False) -> ConvertibleCaseT:
        """
        Convert camel case names to snake case, e.g. the keys of a manifest to the names of a model's fields.

        :param data: A name, or a dictionary or list whose keys are converted at every level.
        :param convert_values: Whether to also convert the strings among the values.
        :returns: A converted copy. See :func:`~smarter.common.utils.conversion.to_snake_case`.
        """

        return utils_to_snake_case(data, convert_values=convert_values)

    def to_camel_case(self, data: ConvertibleCaseT, convert_values: bool = False) -> ConvertibleCaseT:
        """
        Convert snake case names to camel case, e.g. the names of a model's fields to the keys of a manifest.

        :param data: A name, or a dictionary or list whose keys are converted at every level.
        :param convert_values: Whether to also convert the strings among the values.
        :returns: A converted copy. See :func:`~smarter.common.utils.conversion.to_camel_case`.
        """

        return utils_snake_to_camel(data, convert_values=convert_values)

    def rfc1034_compliant_str(self, name: str) -> str:
        """
        Convert the name of a resource to a DNS label, i.e. a part of a host name.

        :param name: The name, e.g. ``my_llmclient``.
        :returns: The label, e.g. ``my-llmclient``. See
            :func:`~smarter.common.utils.rfc1034_compliance.rfc1034_compliant_str`.
        :raises SmarterValueError: If the name has no characters that are valid in a label.
        """

        return utils_rfc1034_compliant_str(name)

    def rfc1034_compliant_to_snake(self, name: str) -> str:
        """
        Convert a DNS label to the name of a resource.

        :param name: The label, e.g. ``my-llmclient``.
        :returns: The name, e.g. ``my_llmclient``. See
            :func:`~smarter.common.utils.rfc1034_compliance.rfc1034_compliant_to_snake`.
        """

        return utils_rfc1034_compliant_to_snake(name)


__all__ = [
    "SmarterHelperMixin",
]
