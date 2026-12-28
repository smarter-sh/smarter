"""
The base class of the platform's unit tests.

Unlike Django's ``TestCase``, :class:`SmarterTestBase` doesn't run each test in a transaction that is rolled back,
because Celery workers and other processes couldn't see the test data. Tests must therefore delete what they create, and
use names that don't conflict with those of other tests. The class generates such names.

.. code-block:: python

    class TestSecret(SmarterTestBase):

        def test_save(self):
            secret = Secret.objects.create(name=self.name, user_profile=self.user_profile)
            self.addCleanup(secret.delete)
            self.assertIsNotNone(secret.pk)

Most tests need a user and an Account, and inherit from
:class:`~smarter.apps.core.account.tests.mixins.TestAccountMixin`, which extends this class.
"""

import csv
import unittest
from typing import Union

import yaml
from django.core.cache import cache
from django.http import HttpRequest
from django.test import RequestFactory

from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import hash_factory, to_snake_case
from smarter.lib import json, logging
from smarter.lib.django.waffle.is_active import clear_switch_cache
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class SmarterTestBase(unittest.TestCase, SmarterHelperMixin):
    """
    Base class of all unit tests.

    Each test class receives a unique ``hash_suffix``, ``name`` and ``uid``, for the names of the resources that it
    creates. The Django cache and the cache of Waffle switches are cleared before each test class.

    Database changes aren't rolled back, so tests must delete the objects that they create.
    """

    name: str
    """A unique name for the resources of the test class, in snake case."""

    hash_suffix: str
    """A random suffix, to be appended to the names of additional resources."""

    uid: str
    """A random 64-character identifier."""

    line_width = 150
    """The width of the banners that delimit the log messages of each test."""

    @classmethod
    def _banner(cls, title: str, fill: str) -> str:
        """
        Return a title centered in a line of fill characters.

        :param title: The title.
        :param fill: The fill character.
        :returns: The line, with a width of about ``line_width``.
        """
        fill_width = (cls.line_width - len(title)) // 2
        fill_characters = fill * fill_width
        banner = fill_characters + title + fill_characters
        return banner

    @classmethod
    def setUpClass(cls) -> None:
        """Generate the unique identifiers of the test class, and clear the caches."""
        super().setUpClass()
        title = " start "
        msg = cls._banner(title, "*")
        logger.debug(msg)
        cls.hash_suffix = SmarterTestBase.generate_hash_suffix()
        cls.name = str(to_snake_case("smarterTestBase_" + cls.hash_suffix))
        cls.uid = SmarterTestBase.generate_uid()
        cache.clear()
        clear_switch_cache()

        logger.debug(
            "Setting up test class with hash suffix: %s",
            cls.hash_suffix,
        )
        logger.debug("Setting up test class with name: %s", cls.name)
        logger.debug("Setting up test class with uid: %s", cls.uid)
        logger.debug(
            "%s",
            logging.SmarterFormattedText.text("Django cache has been cleared", logging.SmarterFormattedText.DARK_RED),
        )

    @classmethod
    def tearDownClass(cls) -> None:
        """Tear down the test class."""
        super().tearDownClass()

    def setUp(self) -> None:
        """Log the start of the test."""
        super().setUp()
        title = f" {self._testMethodName}() "
        msg = self._banner(title, "-")
        logger.debug(msg)

    def tearDown(self) -> None:
        """Log the end of the test."""
        title = f" {self._testMethodName}() "
        msg = self._banner(title, "-")
        logger.debug(msg)
        super().tearDown()

    @classmethod
    def generate_uid(cls) -> str:
        """
        Return a random 64-character hash.

        :returns: The hash.
        """
        return hash_factory(length=64)

    @classmethod
    def get_readonly_yaml_file(cls, file_path: str) -> Union[SmarterDictType, list, None]:
        """
        Read a YAML file.

        :param file_path: The path of the file.
        :returns: The content, or None if the file is empty.
        """
        with open(file_path, encoding="utf-8") as file:
            data = yaml.safe_load(file)
            return data

    @classmethod
    def get_readonly_csv_file(cls, file_path: str) -> list[dict[str, str]]:
        """
        Read a CSV file whose first row contains the column names.

        :param file_path: The path of the file.
        :returns: A dict for each row, keyed by column name.
        """
        with open(file_path, encoding="utf-8") as file:
            reader = csv.DictReader(file)
            rows = list(reader)
            return rows

    @classmethod
    def get_readonly_json_file(cls, file_path: str) -> Union[SmarterDictType, list[SmarterDictType]]:
        """
        Read a JSON file.

        :param file_path: The path of the file.
        :returns: The content.
        """
        with open(file_path, encoding="utf-8") as file:
            data = json.load(file)
            return data

    @staticmethod
    def generate_hash_suffix(length: int = 16) -> str:
        """
        Return a random hash for the names of test resources.

        :param length: The number of characters.
        :returns: The hash.
        """
        return hash_factory(length=length)

    def create_generic_request(self, url: str = "http://example.com") -> HttpRequest:
        """
        Return a POST request with an empty JSON object as its body.

        :param url: The url of the request.
        :returns: The request.
        """
        factory = RequestFactory()
        headers: dict[str, str] = {}
        data: SmarterDictType = {}

        request: HttpRequest = factory.post(path=url, data=data, content_type="application/json", headers=headers)
        return request
