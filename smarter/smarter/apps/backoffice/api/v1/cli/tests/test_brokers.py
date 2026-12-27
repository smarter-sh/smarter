"""Test Api v1 CLI brokers.py coverage gaps."""

import inspect

from django.db import models

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.apps.core.identity.manifest.brokers.account import SAMAccountBroker
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib.typing import required
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestApiCliV1Brokers(SmarterTestBase):
    """Test Api v1 CLI brokers.py coverage gaps."""

    def test_brokers_integrity(self):
        """Test that the brokers dictionary is complete."""
        if not all(item in SAMKinds.all() for item in Brokers.all_brokers()):
            brokers_keys = set(Brokers.all_brokers())
            samkinds_values = set(SAMKinds.all())
            difference = brokers_keys.difference(samkinds_values)
            difference_list = list(difference)
            missing = difference_list[0] if len(difference_list) == 1 else difference_list
            self.fail(msg=f"The following broker(s) is missing from the master BROKERS dictionary: {missing}")

    def test_brokers_get(self):
        """Test that the correct broker is returned for the given kind."""
        account_broker = Brokers.get_broker(SAMKinds.ACCOUNT.value)
        self.assertEqual(account_broker, SAMAccountBroker)

    def test_snake_to_camel(self):
        """Test that snake case strings are converted to camel case correctly."""
        self.assertEqual(Brokers.to_camel_case("snake_case"), "snakeCase")
        self.assertEqual(Brokers.to_camel_case("super_snake_case"), "superSnakeCase")

    def test_get_broker_kind(self):
        """Test that the broker kind is returned correctly from the broker name taking into consideration spelling and case anomalies."""
        self.assertEqual(Brokers.get_broker_kind("Account"), SAMKinds.ACCOUNT.value)
        self.assertEqual(Brokers.get_broker_kind("account"), SAMKinds.ACCOUNT.value)
        self.assertEqual(Brokers.get_broker_kind("accounts"), SAMKinds.ACCOUNT.value)

    def test_all_brokers(self):
        """Test that the full list of brokers contains all Kinds."""
        all_brokers = Brokers.all_brokers()
        all_kinds = SAMKinds.all()

        self.assertEqual(set(all_brokers), set(all_kinds))

    def test_deployable_matches_deploy(self):
        """
        Test that a broker is deployable exactly when its deploy() is implemented.

        deploy() is unimplemented when it raises SAMBrokerNotImplementedError, as
        AbstractBroker's does; a broker that refuses with any other error would
        hide that from this test. The cli api's resources command reports each
        kind's deployable, and the smarter cli builds its deploy commands from it.
        """
        for kind in Brokers.all_brokers():
            broker_class = Brokers.get_broker(kind)
            assert broker_class is not None
            with self.subTest(kind=kind):
                source = inspect.getsource(broker_class.deploy)
                implemented = "SAMBrokerNotImplementedError" not in source and "not implemented" not in source
                self.assertEqual(
                    implemented,
                    broker_class.deployable,
                    f"{broker_class.__name__}.deploy() is {'implemented' if implemented else 'not implemented'}, "
                    f"but {broker_class.__name__}.deployable is {broker_class.deployable}",
                )

    def test_deployable_kinds(self):
        """Test the kinds whose brokers deploy, so that a change to them is deliberate."""
        deployable = sorted(
            kind for kind in Brokers.all_brokers() if required(Brokers.get_broker(kind), f"broker of {kind}").deployable
        )
        self.assertEqual(
            deployable,
            sorted(
                [
                    SAMKinds.AUTH_TOKEN_V2.value,
                    SAMKinds.AUTH_TOKEN.value,
                    SAMKinds.CUSTOM_DOMAIN.value,
                    SAMKinds.LLM_CLIENT.value,
                    SAMKinds.LLM_HOST.value,
                    SAMKinds.LLM_HOST_COMPUTE.value,
                    SAMKinds.USER.value,
                    SAMKinds.VECTORSTORE.value,
                ]
            ),
        )

    def test_every_broker_names_its_meta_model(self):
        """Test that every registered broker class sets ORMMetaModelClass to a Django model, without an instance."""
        for kind in Brokers.all_brokers():
            broker_class = required(Brokers.get_broker(kind), f"broker of {kind}")
            with self.subTest(kind=kind):
                model = broker_class.ORMMetaModelClass
                self.assertTrue(isinstance(model, type) and issubclass(model, models.Model), model)

    def test_owned_models(self):
        """Test the models of the kinds that a user owns, so that a change to them is deliberate."""
        owned = Brokers.owned_models()
        kinds = [kind for kind, _ in owned]
        self.assertEqual(
            sorted(kind for kind in kinds if kind is not None),
            sorted(
                [
                    SAMKinds.API_CONNECTION.value,
                    SAMKinds.AUTH_TOKEN_V2.value,
                    SAMKinds.CATALOG.value,
                    SAMKinds.CUSTOM_DOMAIN.value,
                    SAMKinds.DATABASE.value,
                    SAMKinds.FILE_STORE.value,
                    SAMKinds.GUARDRAIL.value,
                    SAMKinds.INTERVIEW.value,
                    SAMKinds.LLM_CLIENT.value,
                    SAMKinds.LLM_HOST.value,
                    SAMKinds.LLM_HOST_COMPUTE.value,
                    SAMKinds.MCP_CLIENT.value,
                    SAMKinds.ORCHESTRATOR.value,
                    SAMKinds.PROVIDER.value,
                    SAMKinds.PROXY.value,
                    SAMKinds.SECRET.value,
                    SAMKinds.SQL_CONNECTION.value,
                    SAMKinds.VECTORSEARCH.value,
                    SAMKinds.VECTORSTORE.value,
                ]
            ),
        )
        # the plugins share PluginMeta, which is listed once, with no kind: each of its rows names its own.
        self.assertEqual(owned.count((None, PluginMeta)), 1)
        self.assertEqual(kinds.count(None), 1)
        models_listed = [model for _, model in owned]
        self.assertNotIn(Prompt, models_listed)
        for model in models_listed:
            with self.subTest(model=model.__name__):
                self.assertTrue(issubclass(model, MetaDataWithOwnershipModel))
