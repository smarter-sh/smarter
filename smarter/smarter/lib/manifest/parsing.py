r"""
Convert manifests between YAML or JSON text and dicts.

The functions don't validate the content of a manifest, which is the responsibility of the Pydantic model of its kind.

Although YAML is nearly a superset of JSON, JSON text is parsed with the JSON parser. PyYAML doesn't combine the two
escape sequences with which JSON represents a character outside the Basic Multilingual Plane, such as an emoji
(``"\ud83c\udf27"``). The resulting surrogates aren't valid Unicode, and Pydantic rejects them.
"""

import re
from typing import Union

import yaml

from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .exceptions import SAMValidationError


def yaml_error_summary(error: Exception) -> str:
    """
    Summarize a YAML error without quoting the text that caused it.

    A manifest can contain credentials, and error messages are logged. The message of a PyYAML exception quotes the
    invalid line, and its description of the problem can quote a word of it, so the description is truncated at the
    first quotation mark.

    :param error: The exception of PyYAML, or a ``ValueError`` for an invalid value, e.g. a nonexistent date.
    :returns: The summary, e.g. ``line 7, column 10: ScannerError: found undefined alias``.
    """
    summary = type(error).__name__
    problem = getattr(error, "problem", None)
    if isinstance(problem, str):
        # the text before the first quotation mark, single or double.
        description = re.split("['\"]", problem)[0].strip()
        if description:
            summary = f"{summary}: {description}"
    mark = getattr(error, "problem_mark", None)
    if mark is None:
        return summary
    # PyYAML counts lines and columns from 0.
    return f"line {mark.line + 1}, column {mark.column + 1}: {summary}"


def parse_manifest(manifest: Union[str, SmarterDictType]) -> SmarterDictType:
    """
    Parse the YAML or JSON text of a manifest.

    .. code-block:: python

        data = parse_manifest(yaml_text)
        manifest = SAMGuardrail.model_validate(data)

    :param manifest: The text of the manifest. A dict is returned unchanged.
    :returns: The manifest as a dict.
    :raises SAMValidationError: If the text is neither valid YAML nor JSON, or doesn't contain an object.
    """
    if isinstance(manifest, dict):
        return manifest
    if not isinstance(manifest, str):
        raise SAMValidationError(f"A manifest must be YAML or JSON text, not a {type(manifest).__name__}.")
    try:
        data = json.loads(manifest)
    except json.JSONDecodeError:
        try:
            data = yaml.safe_load(manifest)
        except yaml.YAMLError as e:
            raise SAMValidationError(f"The manifest is not valid YAML or JSON: {yaml_error_summary(e)}") from e
    if not isinstance(data, dict):
        raise SAMValidationError(
            f"A manifest must be a YAML object with apiVersion, kind, metadata and spec, not a {type(data).__name__}."
        )
    return data


def read_manifest_file(file_path: str) -> SmarterDictType:
    """
    Read a manifest from a YAML or JSON file.

    :param file_path: The path of the file.
    :returns: The manifest as a dict.
    :raises FileNotFoundError: If the file doesn't exist.
    :raises SAMValidationError: If the file doesn't contain a YAML or JSON object.
    """
    with open(file_path, encoding="utf-8") as file:
        text = file.read()
    data = parse_manifest(text)
    return data


def manifest_to_yaml(data: SmarterDictType) -> str:
    r"""
    Convert a manifest to YAML, preserving the order of its keys.

    .. code-block:: python

        manifest_to_yaml({"apiVersion": "smarter.sh/v1", "kind": "Secret"})
        # 'apiVersion: smarter.sh/v1\nkind: Secret\n'

    :param data: The manifest, or a part of it.
    :returns: The YAML text, in block style, with unescaped non-ASCII characters.
    """
    # sort_keys=False keeps the fields in the dict's order: apiVersion, kind, metadata, spec, status.
    text = yaml.safe_dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)
    return text
