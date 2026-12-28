"""Test configuration Settings class."""

import os

from smarter.apps.backoffice.harness.validators import (
    validate_completion_request,
    validate_messages,
    validate_request_body,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.unittest.base_classes import SmarterTestBase

from ..tests.test_setup import get_test_file


class TestValidators(SmarterTestBase):
    """Test validators."""

    # Get the directory of the current script
    here = os.path.dirname(os.path.abspath(__file__))

    def setUp(self):
        super().setUp()
        # Save current environment variables
        self.saved_env = dict(os.environ)

    def tearDown(self):
        # Restore environment variables
        os.environ.clear()
        os.environ.update(self.saved_env)
        super().tearDown()

    def env_path(self, filename):
        """Return the path to the .env file."""
        return os.path.join(self.here, filename)

    def test_validate_request_body(self):
        """Test validate_request_body."""
        request_body = {"key1": "value1", "key2": "value2"}
        # verify that no exception is raised
        validate_request_body(request_body)

        with self.assertRaises(TypeError):
            validate_request_body("not_a_dict")

    def test_validate_messages(self):
        """Test validate_messages."""
        messages_good = get_test_file("json/messages_good.json")
        messages_bad_role = get_test_file("json/messages_bad_role.json")

        # verify that no exception is raised
        request_body = messages_good
        validate_messages(request_body)

        request_body = messages_bad_role
        with self.assertRaises(SmarterValueError):
            validate_messages(request_body)

    def test_validate_completion_request(self):
        """Test validate_completion_request."""
        request_body = get_test_file("json/passthrough_openai_v2_request.json")
        # verify that no exception is raised
        validate_completion_request(request_body)

        request_body = {
            "prompt": "This is a test",
            "max_completion_tokens": 100,
            "temperature": 0.5,
            "stop": "not_a_list",
        }
        with self.assertRaises(SmarterValueError):
            validate_completion_request(request_body)
