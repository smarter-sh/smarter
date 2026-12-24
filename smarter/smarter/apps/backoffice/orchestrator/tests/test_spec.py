"""Test :mod:`smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec`: what each strategy requires of its harnesses."""

from typing import Any

from pydantic import ValidationError

from smarter.apps.backoffice.orchestrator.enum import (
    HarnessRole,
)
from smarter.apps.backoffice.orchestrator.enum import (
    OrchestrationStrategy as ManifestStrategy,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.const import (
    DEFAULT_ROUTE_THRESHOLD,
    MAX_UTTERANCES,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec import (
    SAMOrchestratorSpecConfig,
    parse_routes,
)
from smarter.apps.backoffice.orchestrator.models.orchestrator import (
    OrchestrationStrategy,
)
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

BILLING: SmarterDictType = {"utterances": ["Why was I charged twice?"]}


def semantic_config(*harnesses: SmarterDictType) -> SAMOrchestratorSpecConfig:
    """A semantic_router spec with these harnesses."""
    data: SmarterDictType = {"strategy": "semantic_router", "harnesses": list(harnesses)}
    return SAMOrchestratorSpecConfig.model_validate(data)


def harness(name: str, config: Any, **fields: Any) -> SmarterDictType:
    """A harness, as a manifest writes it."""
    return {"llmClientName": name, "config": config, **fields}


class TestOrchestratorSpec(SmarterTestBase):
    """Test the strategies' requirements, and the semantic router's routes."""

    def test_strategies_match_the_model(self):
        """The manifest's strategies are the model's."""
        self.assertEqual([strategy.value for strategy in ManifestStrategy], OrchestrationStrategy.values)

    def test_semantic_router(self):
        """Every active harness but the summarizer needs a route; its config keeps its other keys."""
        spec = semantic_config(
            harness("billing", {**BILLING, "threshold": 0.5, "instructions": "Be brief."}),
            harness("general", {"fallback": True}),
            harness("off", {}, isActive=False),
            harness("summary", {}, role=HarnessRole.SUMMARIZER.value),
        )
        self.assertEqual(spec.harnesses[0].config["instructions"], "Be brief.")

    def test_semantic_router_refusals(self):
        """A harness without a route, a config that is invalid, or routes that can't choose, are refused."""
        fallback: SmarterDictType = {"fallback": True}
        refusals = (
            ([harness("a", BILLING), harness("b", {})], "config.fallback: true, of harness 'b'"),
            ([harness("a", fallback)], "at least one harness with config.utterances"),
            ([harness("a", BILLING), harness("b", fallback), harness("c", fallback)], "permits one fallback"),
            ([harness("a", {"utterances": ["  "]})], r"harness 'a': config.utterances.0"),
            ([harness("a", {"utterances": "a string"})], "harness 'a': config.utterances"),
            ([harness("a", {"utterances": ["x"] * (MAX_UTTERANCES + 1)})], "harness 'a': config.utterances"),
            ([harness("a", {**BILLING, "threshold": 1.5})], "harness 'a': config.threshold"),
        )
        for harnesses, message in refusals:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValidationError, message):
                    semantic_config(*harnesses)

    def test_other_strategies_need_no_routes(self):
        """Another strategy's config may hold anything."""
        data: SmarterDictType = {"strategy": "sequential", "harnesses": [harness("a", {"utterances": 1})]}
        SAMOrchestratorSpecConfig.model_validate(data)

    def test_parse_routes(self):
        """Routes are in order, stripped, with the default threshold."""
        routes = parse_routes([("a", {"utterances": [" hello "]}), ("b", {"fallback": True})])
        self.assertEqual(routes[0].utterances, ["hello"])
        self.assertEqual(routes[0].threshold, DEFAULT_ROUTE_THRESHOLD)
        self.assertTrue(routes[1].fallback)
