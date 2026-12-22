"""Test that modules which nothing else imports still load, and that their contents are well formed, e.g. the manifest enum modules that are kept for backward compatibility."""

import importlib
import inspect

from smarter.common.enum import SmarterEnumAbstract as CommonSmarterEnumAbstract
from smarter.lib.manifest.enum import SmarterEnumAbstract as ManifestSmarterEnumAbstract
from smarter.lib.unittest.base_classes import SmarterTestBase

ENUM_MODULES = [
    "smarter.apps.backoffice.connection.manifest.enum",
    "smarter.apps.frontoffice.llmclient.manifest.enum",
    "smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum",
    "smarter.apps.backoffice.proxy.manifest.enum",
    "smarter.apps.backoffice.proxy.manifest.models.enum",
    "smarter.apps.core.secret.manifest.enum",
    "smarter.apps.backoffice.vectorstore.manifest.enum",
]

PLAIN_MODULES = [
    "smarter.apps.backoffice.connection.api.v1.views",
    "smarter.apps.backoffice.connection.tasks",
    "smarter.apps.backoffice.guardrail.exceptions",
    "smarter.apps.core.customdomain.urls",
    "smarter.apps.backoffice.llmhost.enum",
    "smarter.apps.core.account.manifest.models.user_profile",
    "smarter.apps.core.secret.manifest.models.user_profile",
    "smarter.apps.backoffice.provider.tests.utils",
]


class TestModuleImports(SmarterTestBase):
    """Test modules that are not otherwise imported."""

    def test_enum_modules(self):
        """Every enum class in these modules maps upper case names to string values."""
        enum_bases = (CommonSmarterEnumAbstract, ManifestSmarterEnumAbstract)
        for module_name in ENUM_MODULES:
            with self.subTest(module=module_name):
                module = importlib.import_module(module_name)
                enum_classes = [
                    obj
                    for _, obj in inspect.getmembers(module, inspect.isclass)
                    if issubclass(obj, enum_bases) and obj not in enum_bases and obj.__module__ == module_name
                ]
                self.assertTrue(enum_classes)
                for enum_class in enum_classes:
                    members = list(enum_class)
                    self.assertTrue(members, f"{enum_class.__name__} has no members")
                    for member in members:
                        self.assertTrue(member.name.isupper())
                        self.assertIsInstance(member.value, str)

    def test_connection_enum_values(self):
        from smarter.apps.backoffice.connection.manifest.enum import (
            SAMApiConnectionSpecConnectionKeys,
            SAMSqlConnectionSpecConnectionKeys,
        )

        self.assertEqual(SAMApiConnectionSpecConnectionKeys.BASE_URL.value, "baseUrl")
        self.assertEqual(SAMSqlConnectionSpecConnectionKeys.DB_ENGINE.value, "dbEngine")

    def test_plain_modules(self):
        for module_name in PLAIN_MODULES:
            with self.subTest(module=module_name):
                self.assertIsNotNone(importlib.import_module(module_name))

    def test_llmhost_enum_reexports(self):
        """Smarter.apps.llmhost.enum re-exports the manifest enums."""
        from smarter.apps.backoffice.llmhost import enum
        from smarter.apps.backoffice.llmhost.manifest import enum as manifest_enum

        for name in enum.__all__:
            self.assertIs(getattr(enum, name), getattr(manifest_enum, name))

    def test_guardrail_exception(self):
        from smarter.apps.backoffice.guardrail.exceptions import (
            SmarterGuardrailException,
        )
        from smarter.common.exceptions import SmarterException

        self.assertTrue(issubclass(SmarterGuardrailException, SmarterException))
