"""
Read YAML and CSV files into Python data structures.

The functions load a complete file into memory, so they are intended for small files, such as a kubeconfig, or the
manifests and test data of the unit tests. To parse a manifest that a user sends, use
:mod:`smarter.lib.manifest.parsing`, which reports errors in a form that a user can act on.
"""

import csv

import yaml

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


def get_readonly_yaml_file(file_path: str) -> SmarterDictType:
    """
    Read a YAML file.

    The file is parsed with PyYAML's safe loader, which creates only basic Python types. A file from an untrusted source
    therefore can't execute code.

    :param file_path: The path of the file.
    :returns: The content, usually a dictionary. It is a list if the document is one, and None if the file is empty.
    :raises OSError: If the file doesn't exist or can't be read.
    :raises yaml.YAMLError: If the file isn't valid YAML.
    """
    logger.debug("called")
    with open(file_path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def get_readonly_csv_file(file_path):
    """
    Read a CSV file that has column headers in its first row.

    For example, a file with the lines ``name,city`` and ``Jane,Vancouver`` results in
    ``[{"name": "Jane", "city": "Vancouver"}]``.

    :param file_path: The path of the file.
    :returns: A dictionary for each row, keyed by column header. All values are strings.
    :raises OSError: If the file doesn't exist or can't be read.
    """
    with open(file_path, encoding="utf-8") as file:
        reader = csv.DictReader(file)
        return list(reader)


__all__ = [
    "get_readonly_csv_file",
    "get_readonly_yaml_file",
]
