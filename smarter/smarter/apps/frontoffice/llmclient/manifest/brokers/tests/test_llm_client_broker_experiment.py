"""Test the LLMClient broker's ``spec.config.experiment``."""

from typing import Optional

import yaml
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    SAMLLMClientSpecConfigExperiment,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

SPLIT = {
    "name": "luna_vs_4o",
    "mode": "split",
    "variants": [{"name": "b", "weight": 50, "prompt": {"defaultModel": "gpt-4o", "defaultTemperature": 0.3}}],
}


def as_model(experiment: Optional[SmarterDictType]) -> SAMLLMClientSpecConfigExperiment:
    """An experiment's settings, as the manifest's model, which describe writes with its unset settings as null."""
    assert experiment is not None
    return SAMLLMClientSpecConfigExperiment.model_validate(experiment)


class TestLLMClientBrokerExperiment(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing an LLMClient's A/B test."""

    def setUp(self):
        super().setUp()
        self.name = f"test_experiment_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def apply(self, experiment: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with this experiment, and return the LLMClient and the experiment that describe returns."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if experiment is not None:
            config["experiment"] = experiment
        manifest = {
            "apiVersion": "smarter.sh/v1",
            "kind": "LLMClient",
            "metadata": {"name": self.name, "description": "x", "version": "1.0.0"},
            "spec": {"config": config},
        }
        data = parse_manifest(yaml.safe_dump(manifest))
        request = RequestFactory().post("/api/v1/cli/apply/", data=data, content_type="application/json")
        request.user = self.admin_user
        broker = SAMLLMClientBroker(request=request, manifest=data, user_profile=self.user_profile)
        response = broker.apply(request=request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["experiment"]

    def test_round_trip(self):
        llmclient, described = self.apply(SPLIT)
        self.assertEqual(as_model(described), as_model(SPLIT))
        self.assertEqual(llmclient.experiment, SPLIT)
        settings = required(llmclient.experiment_settings(), "experiment")
        self.assertEqual(settings.control_weight(), 50)

    def test_side_by_side_keeps_only_what_it_gives(self):
        side_by_side = {
            "name": "prompts",
            "mode": "sideBySide",
            "variants": [{"name": "b", "prompt": {"defaultSystemRole": "Be brief."}}],
        }
        llmclient, described = self.apply(side_by_side)
        self.assertEqual(as_model(described), as_model(side_by_side))
        self.assertEqual(llmclient.experiment, side_by_side)

    def test_a_manifest_without_it_ends_the_experiment(self):
        self.apply(SPLIT)
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.experiment)
        self.assertIsNone(llmclient.experiment_settings())
        self.assertIsNone(described)
