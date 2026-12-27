# pylint: disable=wrong-import-position
# pylint: disable=duplicate-code
"""
Load the account app's test data from its ``mock_data`` folder.

The module has no tests, although its name begins with ``test_``.
"""

import os

# python stuff
from smarter.lib import json

HERE = os.path.abspath(os.path.dirname(__file__))


def get_test_file(filename: str):
    """
    Return the parsed content of a JSON file.

    :param filename: The file's name in ``mock_data``.
    :returns: The JSON's value.
    """
    path = os.path.join(HERE, "mock_data", filename)
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def get_test_file_path(filename: str):
    """
    Return the path of a file in ``mock_data``.

    :param filename: The file's name.
    :returns: The path, whether or not the file exists.
    """
    path = os.path.join(HERE, "mock_data", filename)
    return path
