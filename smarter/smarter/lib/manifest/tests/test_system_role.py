"""
Test :mod:`smarter.lib.manifest.system_role`.

The LLMClient and plugin manifests' own system roles are tested in their apps.
"""

from unittest.mock import patch

from smarter.lib.manifest import system_role
from smarter.lib.unittest.base_classes import SmarterTestBase

LONG = "a" * (system_role.SMARTER_LONG_SYSTEM_ROLE_LENGTH + 1)


class TestSystemRole(SmarterTestBase):
    """A system role that is unusually long is logged."""

    def test_warning(self):
        with patch.object(system_role, "logger") as logger:
            self.assertEqual(system_role.warn_if_long_system_role("short", "field"), "short")
            logger.warning.assert_not_called()
            self.assertEqual(system_role.warn_if_long_system_role(LONG, "field"), LONG)
            logger.warning.assert_called_once()
