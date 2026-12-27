"""Test :mod:`smarter.apps.core.platform.sam.registry`, the registry of the SAM kinds' brokers."""

from unittest.mock import patch

from smarter_types import SAMKinds

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.platform.sam import registry
from smarter.common.exceptions import SmarterValueError
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestGetModel(SmarterTestBase):
    """Test ``get_model()``, with which a core app gets the model of a kind that a higher app defines."""

    def test_the_brokers_model(self):
        """The model is the one that the kind's broker declares, whatever the case of the kind."""
        self.assertIs(registry.get_model(SAMKinds.PROVIDER.value), Provider)
        self.assertIs(registry.get_model(SAMKinds.PROVIDER.value.lower()), Provider)
        self.assertIs(registry.get_model(SAMKinds.SQL_PLUGIN.value), PluginMeta)

    def test_the_two_names_of_an_api_key(self):
        """``AuthToken`` and its deprecated name have the same model."""
        for kind in (SAMKinds.AUTH_TOKEN_V2, SAMKinds.AUTH_TOKEN):
            with self.subTest(kind=kind.value):
                self.assertIs(registry.get_model(kind.value), SmarterAuthToken)

    def test_a_kind_without_a_broker(self):
        """A kind that no app registered a broker for is an error."""
        with patch.object(registry, "get_broker", return_value=None):
            with self.assertRaises(SmarterValueError):
                registry.get_model(SAMKinds.PROVIDER.value)
