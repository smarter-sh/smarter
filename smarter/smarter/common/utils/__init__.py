"""
General-purpose functions that any part of the platform can use.

The package has no knowledge of Smarter's resources, and depends only on :mod:`smarter.lib` and Python packages, so that
code at every level can import it. Before you write a helper function, check whether one of these modules already
provides it:

- :mod:`~smarter.common.utils.conversion` and :mod:`~smarter.common.utils.decorators`: camel case and snake case.
- :mod:`~smarter.common.utils.dict`: sorting and comparing dictionaries.
- :mod:`~smarter.common.utils.request`, :mod:`~smarter.common.utils.request_to_json` and
  :mod:`~smarter.common.utils.uri`: Django requests.
- :mod:`~smarter.common.utils.networks`: IP addresses and networks.
- :mod:`~smarter.common.utils.rfc1034_compliance`: host names.
- :mod:`~smarter.common.utils.redis_url`: Redis urls.
- :mod:`~smarter.common.utils.utils`: random strings, encryption keys, and masking of sensitive values for the log.
- :mod:`~smarter.common.utils.environment_settings`: logging of the configuration.
- :mod:`~smarter.common.utils.file_handlers`: YAML and CSV files.
- :mod:`~smarter.common.utils.diagnostics`, :mod:`~smarter.common.utils.version` and
  :mod:`~smarter.common.utils.repository`: information about the running software.

The most common functions can be imported from the package itself, e.g.
``from smarter.common.utils import to_snake_case``.
"""

from .conversion import (
    ConvertibleCaseT,
    ConvertibleCaseType,
    search_replace,
    to_camel_case,
    to_snake_case,
)
from .decorators import camel_case, snake_case
from .diagnostics import get_diagnostics
from .dict import dict_is_contained_in, dict_is_subset, recursive_sort_dict
from .environment_settings import (
    environment_setting_log_value,
    get_environment_settings,
    get_environment_variables,
    log_environment_settings,
    log_environment_variables,
)
from .file_handlers import get_readonly_csv_file, get_readonly_yaml_file
from .repository import get_repository_url
from .request import is_authenticated_request
from .request_to_json import RequestData, request_to_json
from .rfc1034_compliance import rfc1034_compliant_str, rfc1034_compliant_to_snake
from .uri import smarter_build_absolute_uri
from .utils import (
    ENVIRONMENT_VARIABLE_PREFIX,
    bool_environment_variable,
    generate_fernet_encryption_key,
    hash_factory,
    is_async_context,
    mask_email,
    mask_identifier,
    mask_quoted_values,
    mask_string,
    mask_url_paths,
    mask_url_query,
)
from .version import get_semantic_version

__all__ = [
    "ENVIRONMENT_VARIABLE_PREFIX",
    "camel_case",
    "snake_case",
    "is_async_context",
    "bool_environment_variable",
    "to_snake_case",
    "dict_is_contained_in",
    "dict_is_subset",
    "environment_setting_log_value",
    "get_environment_settings",
    "get_environment_variables",
    "log_environment_settings",
    "log_environment_variables",
    "generate_fernet_encryption_key",
    "get_repository_url",
    "get_semantic_version",
    "hash_factory",
    "is_authenticated_request",
    "smarter_build_absolute_uri",
    "get_diagnostics",
    "get_readonly_csv_file",
    "get_readonly_yaml_file",
    "mask_email",
    "mask_identifier",
    "mask_quoted_values",
    "mask_url_paths",
    "mask_string",
    "mask_url_query",
    "rfc1034_compliant_str",
    "rfc1034_compliant_to_snake",
    "recursive_sort_dict",
    "request_to_json",
    "RequestData",
    "uri",
    "to_camel_case",
    "search_replace",
    "ConvertibleCaseT",
    "ConvertibleCaseType",
]
