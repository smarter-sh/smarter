"""
Test the list of shared resources that an account would lose by turning ``use_shared_resources`` off.

It covers :mod:`smarter.apps.core.account.hierarchy.shared_in_use`, and the Account page's API for it.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.orchestrator.models import (
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.hierarchy.shared_in_use import (
    shared_in_use,
    stops_when_not_shared,
)
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientGuardrails
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .mixins import TestAccountMixin


class TestSharedInUse(TestAccountMixin):
    """
    Test which shared resources in use the list names, and who may see their names.

    The list covers the account and those under it, with the uses that would stop working first. A user who may not see
    a resource gets only its count. In the class's company, the IT department shares with the whole company, and HR, and
    the team under HR, use what IT shares: a Guardrail and an LLMClient. A shared Secret that nobody uses must not be
    listed. Each account has a staff user, and :meth:`get` requests the list as one of them.
    """

    company: Account
    it: Account
    hr: Account
    team: Account
    profiles: dict[str, UserProfile]
    guardrail: Guardrail
    shared_llmclient: LLMClient
    prefix: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prefix = f"test_in_use_{cls.hash_suffix}"
        cls.company = Account.objects.create(company_name=f"{cls.prefix} Company")
        cls.it = Account.objects.create(company_name=f"{cls.prefix} IT", parent=cls.company, share_scope=cls.company)
        cls.hr = Account.objects.create(company_name=f"{cls.prefix} HR", parent=cls.company)
        cls.team = Account.objects.create(company_name=f"{cls.prefix} Team", parent=cls.hr)
        cls.profiles = {}
        with patch.object(AccountContact, "send_welcome_email"):
            for name, account in (("company", cls.company), ("it", cls.it), ("hr", cls.hr), ("team", cls.team)):
                username = f"{cls.prefix}_{name}"
                user = User.objects.create_user(username, email=f"{username}@example.com", is_staff=True)
                cls.profiles[name] = UserProfile.objects.create(user=user, account=account, is_test=True)
        cls.guardrail = Guardrail.objects.create(
            sharing="shared", user_profile=cls.profiles["it"], name=f"{cls.prefix}_pii"
        )
        cls.shared_llmclient = LLMClient.objects.create(
            sharing="shared", user_profile=cls.profiles["it"], name=f"{cls.prefix}_helper"
        )
        # shared, but nobody uses it.
        Secret.objects.create(
            user_profile=cls.profiles["it"], name=f"{cls.prefix}_unused", encrypted_value=Secret.encrypt("v")
        )
        for name in ("hr", "team"):
            llmclient = LLMClient.objects.create(user_profile=cls.profiles[name], name=f"{cls.prefix}_{name}")
            LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=cls.guardrail)
        orchestrator = Orchestrator.objects.create(user_profile=cls.profiles["team"], name=f"{cls.prefix}_flow")
        OrchestratorHarness.objects.create(orchestrator=orchestrator, llmclient=cls.shared_llmclient)

    @classmethod
    def tearDownClass(cls):
        for profile in cls.profiles.values():
            for model in (Orchestrator, LLMClient, Guardrail, Secret):
                model.objects.filter(user_profile=profile).delete()
            user = profile.user
            AccountContact.objects.filter(email=user.email).delete()
            profile.delete()
            user.delete()
        for account in (cls.team, cls.hr, cls.it, cls.company):
            account.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.shared_in_use}")

    def get(self, user: User, account: Account, status: int = HTTPStatus.OK) -> SmarterDictType:
        """Return the response's JSON for an account, as a user."""
        self.client.force_login(user)
        response = self.client.get(self.url, {"account": str(account.account_number)})
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def test_what_an_account_and_those_under_it_use(self):
        """Uses that would stop are first, and a resource that no one uses isn't listed."""
        orchestrated, guarded = shared_in_use(self.hr)
        self.assertEqual((orchestrated.kind, orchestrated.resource), ("LLMClient", self.shared_llmclient))
        self.assertTrue(orchestrated.stops)
        self.assertEqual(
            [(kind, user.name) for kind, user in orchestrated.users], [("Orchestrator", f"{self.prefix}_flow")]
        )
        self.assertEqual((guarded.kind, guarded.resource), ("Guardrail", self.guardrail))
        self.assertFalse(guarded.stops)
        self.assertEqual({user.name for _, user in guarded.users}, {f"{self.prefix}_hr", f"{self.prefix}_team"})

    def test_nothing_is_lost(self):
        """The company loses nothing, as no account outside it shares with it; nor does one that already refuses."""
        self.assertEqual(shared_in_use(self.company), [])
        self.hr.use_shared_resources = False
        self.hr.save()
        self.addCleanup(self.hr.save)
        self.addCleanup(setattr, self.hr, "use_shared_resources", True)
        self.assertEqual(shared_in_use(self.hr), [])

    def test_what_stops(self):
        """A Provider that is used by name stops, because it is looked up for each prompt; a linked resource doesn't."""
        provider = SAMKinds.PROVIDER.value
        self.assertTrue(stops_when_not_shared(provider, SAMKinds.LLM_CLIENT.value))
        self.assertFalse(stops_when_not_shared(provider, SAMKinds.PROXY.value))
        self.assertFalse(stops_when_not_shared(SAMKinds.SECRET.value, SAMKinds.MCP_CLIENT.value))
        # a Catalog looks its source up by name for each load.
        for source in (SAMKinds.SQL_PLUGIN, SAMKinds.MCP_CLIENT):
            self.assertTrue(stops_when_not_shared(source.value, SAMKinds.CATALOG.value))
            self.assertFalse(stops_when_not_shared(source.value, SAMKinds.LLM_CLIENT.value))

    def create_provider(self, user_profile: UserProfile) -> Provider:
        """Create an active Provider, which always has the same name."""
        provider = Provider.objects.create(
            user_profile=user_profile, name=f"{self.prefix}_provider", base_url="https://api.example.com/v1/"
        )
        self.addCleanup(provider.delete)
        Provider.objects.filter(pk=provider.pk).update(is_active=True)
        return provider

    def test_a_shared_provider(self):
        """Its users stop, unless the Smarter account has a Provider of the same name, which they would find instead."""
        shared = self.create_provider(self.profiles["it"])
        assistant = LLMClient.objects.get(user_profile=self.profiles["hr"])
        LLMClient.objects.filter(pk=assistant.pk).update(provider=shared.name)
        provider_uses = [use for use in shared_in_use(self.hr) if use.kind == "Provider"]
        self.assertEqual([(use.resource, use.stops) for use in provider_uses], [(shared, True)])
        self.assertEqual(provider_uses[0].users, [("LLMClient", assistant)])
        # one that HR can't read doesn't help.
        self.create_provider(self.profiles["company"])
        self.assertIn("Provider", [use.kind for use in shared_in_use(self.hr)])
        with patch.object(AccountContact, "send_welcome_email"):
            smarter = UserProfile.objects.create(
                user=self.profiles["it"].user,
                account=Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER),
                is_test=True,
            )
        self.addCleanup(smarter.delete)
        self.create_provider(smarter)
        self.assertNotIn("Provider", [use.kind for use in shared_in_use(self.hr)])

    def test_a_superuser_sees_every_name(self):
        self.assertEqual(self.url, "/api/web/account/shared-in-use/")
        resources = self.get(self.admin_user, self.hr)["resources"]
        self.assertEqual([resource["name"] for resource in resources], [f"{self.prefix}_helper", f"{self.prefix}_pii"])
        names = [f"LLMClient {self.prefix}_hr", f"LLMClient {self.prefix}_team"]
        self.assertEqual(resources[1]["usedBy"], names)
        self.assertEqual(resources[1]["otherUses"], 0)

    def test_staff_above_see_no_names_of_what_is_not_theirs(self):
        """The company's staff may read what IT shares, but not HR's resources, which are only counted."""
        resources = self.get(self.profiles["company"].user, self.hr)["resources"]
        self.assertEqual([resource["name"] for resource in resources], [f"{self.prefix}_helper", f"{self.prefix}_pii"])
        self.assertEqual(resources[1]["usedBy"], [])
        self.assertEqual(resources[1]["otherUses"], 2)
        # nor the name of a resource that isn't shared with them.
        Account.objects.filter(pk=self.it.pk).update(parent=self.hr, share_scope=self.hr)
        self.addCleanup(self.it.save)
        self.it.invalidate_hierarchy()
        names = [resource["name"] for resource in self.get(self.profiles["company"].user, self.team)["resources"]]
        self.assertEqual(names, ["", ""])

    def test_only_those_who_may_change_the_setting(self):
        """HR's own staff and other users can't request the list."""
        self.get(self.profiles["hr"].user, self.hr, status=HTTPStatus.NOT_FOUND)
        self.get(self.profiles["hr"].user, self.it, status=HTTPStatus.NOT_FOUND)
        self.get(self.non_admin_user, self.hr, status=HTTPStatus.FORBIDDEN)
