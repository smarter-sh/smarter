"""Test :mod:`smarter.apps.core.platform.checks`, the system check that every platform service has a provider."""

from unittest.mock import patch

from django.core.checks import run_checks

from smarter.apps.core.platform import services
from smarter.apps.core.platform.checks import (
    MISSING_SERVICE_ID,
    check_platform_services,
    missing_service_errors,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestPlatformServicesCheck(SmarterTestBase):
    """
    Test that ``manage.py check`` reports a platform service that no app provides.

    The core apps call other apps through these services, so a missing provider would otherwise fail only when the
    service is first used. The test removes a provider from the registry with ``patch.dict``.
    """

    def test_nothing_missing(self):
        """Every service has a provider, so there is no error."""
        self.assertEqual(missing_service_errors(), [])
        self.assertEqual(check_platform_services(), [])

    def test_a_missing_service(self):
        """A service without a provider is one error, which names it, and manage.py check reports it."""
        with patch.dict(services._service_paths, clear=False):
            del services._service_paths[services.CONSOLE_SESSION]
            errors = missing_service_errors()
            messages = run_checks()
        self.assertEqual([error.id for error in errors], [MISSING_SERVICE_ID])
        self.assertIn(services.CONSOLE_SESSION, errors[0].msg)
        ids = [message.id for message in messages]
        self.assertIn(MISSING_SERVICE_ID, ids)
