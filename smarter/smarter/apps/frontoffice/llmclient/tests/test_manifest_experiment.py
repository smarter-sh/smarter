"""Test the LLMClient manifest's spec.config.experiment."""

from pydantic import ValidationError

from smarter.apps.core.manifest.models import client_manifest_validation
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec import (
    SAMLLMClientSpec,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    SAMLLMClientSpecConfigExperiment,
)
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase


def variant(name: str = "b", weight: int | None = None, **prompt) -> SmarterDictType:
    """A variant that changes the model, unless other prompt settings are given."""
    if not prompt:
        prompt = {"defaultModel": "gpt-4o"}
    result: SmarterDictType = {"name": name, "prompt": prompt}
    if weight is not None:
        result["weight"] = weight
    return result


class TestLLMClientExperiment(SmarterTestBase):
    """Test the settings of an LLMClient's A/B test."""

    def experiment(self, **settings) -> SAMLLMClientSpecConfigExperiment:
        """An experiment of these settings, side by side with one variant unless they say otherwise."""
        values: SmarterDictType = {"name": "luna_vs_sol", "mode": "sideBySide", "variants": [variant()]}
        values.update(settings)
        return SAMLLMClientSpecConfigExperiment.model_validate(values)

    def assertInvalid(self, message: str, **settings):
        """Assert that these settings are refused, with an error that says this."""
        with self.assertRaises(ValidationError) as caught:
            self.experiment(**settings)
        self.assertIn(message, str(caught.exception))

    def test_side_by_side(self):
        experiment = self.experiment()
        self.assertEqual(experiment.side_by_side_percent(), 10)
        self.assertEqual(self.experiment(sideBySide={"percent": 25}).side_by_side_percent(), 25)
        self.assertEqual(required_name(experiment.variant_named("b")), "b")
        self.assertIsNone(experiment.variant_named("a"))

    def test_split(self):
        experiment = self.experiment(mode="split", variants=[variant("b", 30), variant("c", 20)])
        self.assertEqual(experiment.control_weight(), 50)

    def test_names(self):
        self.assertInvalid("must start with a lower-case letter", name="Luna vs Sol")
        self.assertInvalid("must start with a lower-case letter", variants=[variant("1b")])
        self.assertInvalid("the control's name", variants=[variant("a")])
        self.assertInvalid("two variants are named 'b'", variants=[variant(), variant()])

    def test_weights(self):
        self.assertInvalid("only a split experiment uses", variants=[variant("b", 50)])
        self.assertInvalid("needs a weight", mode="split", variants=[variant()])
        self.assertInvalid("leaves the control nothing", mode="split", variants=[variant("b", 60), variant("c", 40)])
        self.assertInvalid("mode: sideBySide only", mode="split", sideBySide={}, variants=[variant("b", 50)])

    def test_a_variant_changes_something(self):
        self.assertInvalid("changes nothing", variants=[{"name": "b", "prompt": {}}])

    def test_limits(self):
        self.assertInvalid("less than or equal to 100", sideBySide={"percent": 101})
        self.assertInvalid("less than or equal to 1", variants=[variant(defaultTemperature=2)])
        self.assertInvalid("at least 1 item", variants=[])
        self.assertInvalid("Input should be 'sideBySide' or 'split'", mode="both")


def required_name(found) -> str:
    """The name of a variant that was found."""
    assert found is not None
    return found.name


class TestLLMClientExperimentModels(SmarterTestBase):
    """Test that each variant must suit its model, as the LLMClient's own settings must."""

    def spec(self, changes: SmarterDictType, provider: str = "openai") -> SmarterDictType:
        """A spec with a tool, whose experiment's variant makes these changes."""
        return {
            "config": {
                "prompt": {"provider": provider, "defaultModel": "gpt-6-luna"},
                "experiment": {"name": "models", "mode": "sideBySide", "variants": [{"name": "b", "prompt": changes}]},
            },
            "plugins": ["weather"],
        }

    def test_a_variant_that_suits_its_model(self):
        with client_manifest_validation():
            SAMLLMClientSpec.model_validate(self.spec({"defaultModel": "gpt-4o"}))

    def test_a_variant_that_doesnt(self):
        with self.assertRaises(ValidationError) as caught, client_manifest_validation():
            SAMLLMClientSpec.model_validate(self.spec({"defaultModel": "gpt-6.1-sol"}))
        self.assertIn("variant 'b' doesn't suit its model", str(caught.exception))

    def test_a_variant_of_another_provider_is_not_checked(self):
        with client_manifest_validation():
            SAMLLMClientSpec.model_validate(self.spec({"provider": "anthropic", "defaultModel": "gpt-6.1-sol"}))
        with client_manifest_validation():
            SAMLLMClientSpec.model_validate(self.spec({"defaultModel": "gpt-4o"}, provider="anthropic"))
