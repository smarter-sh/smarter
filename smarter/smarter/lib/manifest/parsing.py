"""
Parse a manifest's text, YAML or JSON, into the dict that its Pydantic model validates, and write a dict back as YAML.

A manifest arrives as text: a file, a request body, or a string that an extension or a
management command passes on. This module turns that text into a dict, and a dict back into
the YAML that ``smarter describe`` prints, and nothing more.
Whether the dict is a valid manifest, i.e. whether it has an ``apiVersion``, a ``kind``,
``metadata`` and a ``spec`` of the right types, is decided by the kind's Pydantic model.

YAML is a superset of JSON, but JSON text is read with the JSON parser all the same. A JSON
encoder writes a character outside the Basic Multilingual Plane, such as the emoji 🌧, as a
pair of escapes, ``"\\ud83c\\udf27"``. The JSON parser joins the pair into the one character,
while PyYAML reads each escape on its own, as a lone surrogate, which is not valid Unicode, and
which Pydantic rejects ("unable to parse raw data as a unicode string"). Text that isn't JSON
is read as YAML.
"""

import re
from typing import Union

import yaml

from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .exceptions import SAMValidationError


def yaml_error_summary(error: Exception) -> str:
    """
    Return where a YAML text could not be parsed, and why, without quoting the text.

    e.g. ``line 7, column 10: ScannerError: found undefined alias``.

    A manifest can contain a credential, as a Secret's does, and an error message is written to the log. PyYAML's own
    message quotes the line that it could not parse. Its description of the problem can quote a word of the line,
    e.g. a password that starts with an asterisk, which YAML reads as an alias. The description is therefore cut at its
    first quotation mark.

    :param error: The error that PyYAML raised, or a ValueError that it raised for a value, e.g. an impossible date.
    :returns: The summary, in one line.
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
    Parse a manifest's YAML or JSON text into a dict.

    .. code-block:: python

        data = parse_manifest(yaml_text)
        manifest = SAMGuardrail.model_validate(data)

    :param manifest: The manifest, as YAML or JSON text, or as a dict, which is returned as is.
    :returns: The manifest, as a dict.
    :raises SAMValidationError: If the text is not valid YAML, or is not a YAML object, e.g. a
        list or a plain string.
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
    Read a manifest file, YAML or JSON, into a dict.

    :param file_path: The path of the manifest file.
    :returns: The manifest, as a dict.
    :raises FileNotFoundError: If there is no such file.
    :raises SAMValidationError: If the file is not a YAML or JSON object.
    """
    with open(file_path, encoding="utf-8") as file:
        text = file.read()
    data = parse_manifest(text)
    return data


def manifest_to_yaml(data: SmarterDictType) -> str:
    """
    Return a manifest as YAML, in the order of its fields, as ``smarter describe`` prints it.

    .. code-block:: python

        manifest_to_yaml({"apiVersion": "smarter.sh/v1", "kind": "Secret"})
        # 'apiVersion: smarter.sh/v1\\nkind: Secret\\n'

    :param data: The manifest, or any part of one.
    :returns: The YAML, in block style, with non-ASCII characters written as they are.
    """
    # sort_keys=False keeps the fields in the dict's order: apiVersion, kind, metadata, spec, status.
    text = yaml.safe_dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)
    return text
