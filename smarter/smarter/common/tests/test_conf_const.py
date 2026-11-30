"""Test smarter.common.conf.const: when the settings warn that no .env was loaded."""

from unittest import TestCase

from smarter.common.conf.const import ENVIRONMENT_VARIABLE, dotenv_is_missing


class TestDotenvIsMissing(TestCase):
    """The .env warning is for a process given no environment, not for a container or a pod given it another way."""

    def test_a_loaded_dotenv_is_not_missing(self):
        """A .env file that load_dotenv() read is never missing."""
        self.assertFalse(dotenv_is_missing(True, {}))

    def test_a_container_given_the_environment_is_not_missing(self):
        """Docker-compose's env_file, or the Helm chart, set the variables: the image has no .env, on purpose."""
        self.assertFalse(dotenv_is_missing(False, {ENVIRONMENT_VARIABLE: "local"}))
        self.assertFalse(dotenv_is_missing(False, {ENVIRONMENT_VARIABLE: "prod"}))

    def test_no_dotenv_and_no_environment_is_missing(self):
        """Without a .env file, and without the variables from elsewhere, the settings warn."""
        self.assertTrue(dotenv_is_missing(False, {"PATH": "/usr/bin"}))
