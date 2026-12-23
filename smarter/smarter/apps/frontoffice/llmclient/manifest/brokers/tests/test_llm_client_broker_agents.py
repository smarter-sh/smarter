"""Test the LLMClient broker's ``spec.config.agents``: the other LLMClients that an LLMClient's LLM may ask."""

from typing import Optional

import yaml
from django.test import RequestFactory
from pydantic import ValidationError

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.common import (
    SAMLLMClientBrokerError,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.agents import (
    SAMLLMClientSpecConfigAgents,
    SAMLLMClientSpecConfigAgentsLLMClient,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAgent
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.broker import SAMBrokerNotFoundError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

APPLY = SmarterJournalCliCommands("apply")
"""The journal command of the relations step, for its errors."""


class TestLLMClientBrokerAgents(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing an LLMClient's agents, and what they keep from being deleted."""

    def setUp(self):
        super().setUp()
        self.name = f"test_agents_{self.hash_suffix}"
        self.agent = self.new_llmclient(self.user_profile, "registrar")
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def new_llmclient(self, user_profile: UserProfile, role: str) -> LLMClient:
        """An LLMClient of the profile, deleted after the test."""
        llmclient = LLMClient.objects.create(
            sharing="shared",
            name=f"test_agent_{role}_{self.hash_suffix}",
            description=f"The {role}.",
            user_profile=user_profile,
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        return llmclient

    def broker(
        self, agents: Optional[SmarterDictType], user_profile: Optional[UserProfile] = None
    ) -> SAMLLMClientBroker:
        """Return a broker of a manifest with these settings, applied by the profile, the test's owner by default."""
        profile = user_profile or self.user_profile
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if agents is not None:
            config["agents"] = agents
        manifest = {
            "apiVersion": "smarter.sh/v1",
            "kind": "LLMClient",
            "metadata": {"name": self.name, "description": "x", "version": "1.0.0"},
            "spec": {"config": config},
        }
        data = parse_manifest(yaml.safe_dump(manifest))
        request = RequestFactory().post("/api/v1/cli/apply/", data=data, content_type="application/json")
        request.user = profile.user
        self.request = request
        broker = SAMLLMClientBroker(request=request, manifest=data, user_profile=profile)
        return broker

    def apply(
        self, agents: Optional[SmarterDictType], user_profile: Optional[UserProfile] = None
    ) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with these settings, and return the LLMClient and the settings that describe returns."""
        broker = self.broker(agents, user_profile)
        response = broker.apply(request=self.request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["agents"]

    def test_round_trip(self):
        """The agents are linked as applied, and describe returns them."""
        agents = {
            "llmClients": [{"name": self.agent.name, "description": "Knows which courses have seats left."}],
            "maxPerConversation": 5,
        }
        llmclient, described = self.apply(agents)
        expected = {
            "llmClients": [{**agents["llmClients"][0], "accountNumber": None}],  # type: ignore[index]
            "maxPerConversation": 5,
        }
        self.assertEqual(described, expected)
        self.assertEqual(llmclient.agents_max_per_conversation, 5)
        links = LLMClientAgent.links_of(llmclient)
        self.assertEqual(
            [(link.agent, link.description) for link in links], [(self.agent, "Knows which courses have seats left.")]
        )

    def test_applying_again_changes_only_what_changed(self):
        """A new description is saved, an agent left out is unlinked, and a manifest without agents unlinks all."""
        second = self.new_llmclient(self.user_profile, "bursar")
        llmclient, _ = self.apply({"llmClients": [{"name": self.agent.name}, {"name": second.name}]})
        self.assertEqual(LLMClientAgent.objects.filter(llmclient=llmclient).count(), 2)
        broker = self.broker({"llmClients": [{"name": self.agent.name, "description": "new"}]})
        manifest = required(broker.manifest, "manifest")
        self.assertTrue(broker._apply_agents(manifest, llmclient, APPLY))
        self.assertFalse(broker._apply_agents(manifest, llmclient, APPLY))
        links = LLMClientAgent.links_of(llmclient)
        self.assertEqual([(link.agent, link.description) for link in links], [(self.agent, "new")])
        llmclient, described = self.apply(None)
        self.assertIsNone(described)
        self.assertIsNone(llmclient.agents_max_per_conversation)
        self.assertFalse(LLMClientAgent.objects.filter(llmclient=llmclient).exists())

    def test_an_unknown_llmclient_is_not_found(self):
        """The apply fails as a whole, so no LLMClient is left behind."""
        broker = self.broker({"llmClients": [{"name": "no_such_llmclient"}]})
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.apply(request=self.request)
        self.assertFalse(LLMClient.objects.filter(name=self.name).exists())

    def test_an_llmclient_may_not_list_itself(self):
        self.apply(None)
        broker = self.broker({"llmClients": [{"name": self.name}]})
        with self.assertRaisesRegex(SAMLLMClientBrokerError, "the LLMClient itself"):
            broker.apply(request=self.request)

    def test_an_agent_of_another_account(self):
        """Another account's LLMClient is found by accountNumber only if the owner may read it, and describes with it."""
        _, department, department_profile = mortal_user_factory()
        self.addCleanup(department.delete)
        agent = self.new_llmclient(department_profile, "department")
        agents = {"llmClients": [{"name": agent.name, "accountNumber": department.account_number}]}
        # the owner isn't a member of the department: refused, as if it didn't exist.
        broker = self.broker(agents, self.non_admin_user_profile)
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.apply(request=self.request)
        membership = UserProfile.objects.create(
            user=self.non_admin_user, account=department, name=f"test_agents_member_{self.hash_suffix}"
        )
        self.addCleanup(UserProfile.objects.filter(pk=membership.pk).delete)
        _, described = self.apply(agents, self.non_admin_user_profile)
        entry = required(described, "described")["llmClients"][0]
        self.assertEqual(entry["accountNumber"], department.account_number)

    def test_an_agent_can_not_be_deleted_while_another_asks_it(self):
        """The LLMClient that asks is a dependent of its agent, and the agent is among its references."""
        llmclient, _ = self.apply({"llmClients": [{"name": self.agent.name}]})
        dependents = dict(SAMLLMClientBroker.dependents(self.agent))
        self.assertEqual(list(dependents[SAMKinds.LLM_CLIENT.value]), [llmclient])
        self.assertTrue(SAMLLMClientBroker.has_dependents(self.agent))
        references = SAMLLMClientBroker.references(llmclient)
        referenced = [list(rows) for kind, rows in references if kind == SAMKinds.LLM_CLIENT.value]
        self.assertEqual(referenced, [[self.agent]])

    def test_a_clone_asks_the_same_agents(self):
        llmclient, _ = self.apply({"llmClients": [{"name": self.agent.name, "description": "kept"}]})
        clone = llmclient.clone(new_name=f"test_agents_clone_{self.hash_suffix}")
        self.addCleanup(LLMClient.objects.filter(pk=clone.pk).delete)
        links = LLMClientAgent.links_of(clone)
        self.assertEqual([(link.agent, link.description) for link in links], [(self.agent, "kept")])
        self.assertEqual(clone.agents_max_per_conversation, llmclient.agents_max_per_conversation)

    def test_the_limits(self):
        """At least one agent and at most ten, each once, a description of 1,000 characters, and 1 to 20 questions."""
        one = {"name": "a"}
        for value in (0, 21):
            with self.subTest(maxPerConversation=value):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigAgents.model_validate({"llmClients": [one], "maxPerConversation": value})
        for llmclients in ([], [{"name": f"a{i}"} for i in range(11)], [one, one]):
            with self.subTest(llmClients=llmclients):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigAgents.model_validate({"llmClients": llmclients})
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigAgentsLLMClient(name="a", description="x" * 1001)
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigAgentsLLMClient(name="")
