"""Functions that read YAML and CSV files."""

import csv

import yaml

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


def get_readonly_yaml_file(file_path: str) -> SmarterDictType:
    """
    Read a YAML file.

    :param file_path: The path of the file.
    :returns: The content of the file, which is None if the file is empty.
    :raises OSError: If the file can't be read.
    :raises yaml.YAMLError: If the file isn't valid YAML.
    """
    logger.debug("called")
    with open(file_path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def get_readonly_csv_file(file_path):
    """
    Read a CSV file whose first row contains the column headers.

    :param file_path: The path of the file.
    :returns: A dictionary for each row, keyed by the column headers.
    :raises OSError: If the file can't be read.
    """
    with open(file_path, encoding="utf-8") as file:
        reader = csv.DictReader(file)
        return list(reader)


__all__ = [
    "get_readonly_csv_file",
    "get_readonly_yaml_file",
]
