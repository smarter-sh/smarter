"""
Test the LLMClient manifest's ``spec.guardrails``, and the LLMClientGuardrails model.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import copy
import os
from typing import TYPE_CHECKING

import yaml

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientExtensions,
    LLMClientGuardrails,
)
from smarter.lib import json
from smarter.lib.manifest.broker import SAMBrokerNotFoundError
from smarter.lib.manifest.parsing import parse_manifest

from .base_classes import GuardrailTestBase, get_test_data

if TYPE_CHECKING:
    from smarter.apps.backoffice.guardrail.models import Guardrail

LLMCLIENT_NAME = "test_guardrail_llmclient"
BUILTIN = "pii_redaction_input"


class TestLLMClientGuardrails(TestSAMBrokerBaseClass, GuardrailTestBase):
    """Test that applying an LLMClient manifest attaches, detaches and describes its Guardrails."""

    guardrail: "Guardrail"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guardrail = cls.create_guardrail("test_guardrail")

    @classmethod
    def tearDownClass(cls):
        LLMClient.objects.filter(user_profile__account=cls.account).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("llmclient.yaml")
        self.addCleanup(LLMClient.objects.filter(user_profile=self.user_profile, name=LLMCLIENT_NAME).delete)

    @property
    def SAMBrokerClass(self):
        return SAMLLMClientBroker

    def apply(self, guardrails=None) -> SAMLLMClientBroker:
        """Apply ./data/llmclient.yaml, with spec.guardrails replaced by ``guardrails`` if given."""
        data = copy.deepcopy(get_test_data("llmclient.yaml"))
        if guardrails is not None:
            data["spec"]["guardrails"] = guardrails
        broker = SAMLLMClientBroker(request=self.request, manifest=parse_manifest(yaml.safe_dump(data)))
        broker.apply(self.request, **self.kwargs)
        return broker

    def llmclient(self) -> LLMClient:
        return LLMClient.objects.get(user_profile=self.user_profile, name=LLMCLIENT_NAME)

    def linked(self) -> list[str]:
        """Return the names of the LLMClient's Guardrails."""
        return sorted(link.guardrail.name for link in LLMClientGuardrails.objects.filter(llmclient=self.llmclient()))

    def test_apply_attaches(self):
        """Test that applying the LLMClient attaches its Guardrails, and not as Extensions."""
        self.apply()
        self.assertEqual(self.linked(), ["test_guardrail"])
        self.assertFalse(LLMClientExtensions.objects.filter(llmclient=self.llmclient()).exists())

    def test_apply_is_idempotent(self):
        """Test that applying the same manifest again keeps the Guardrails attached."""
        self.apply()
        self.apply()
        self.assertEqual(self.linked(), ["test_guardrail"])

    def test_apply_builtin(self):
        """Test that an LLMClient may use a built-in guardrail of the Smarter admin user."""
        from smarter.apps.backoffice.guardrail.models import (
            Guardrail,  # pylint: disable=import-outside-toplevel
        )

        if not Guardrail.objects.filter(
            name=BUILTIN, user_profile=smarter_cached_objects.smarter_admin_user_profile
        ).exists():
            self.skipTest("the built-in guardrails are not installed.")
        self.apply(["test_guardrail", BUILTIN])
        self.assertEqual(self.linked(), sorted(["test_guardrail", BUILTIN]))

    def test_apply_detaches(self):
        """Test that removing a Guardrail from spec.guardrails detaches it."""
        second = self.new_guardrail("test_guardrail_second")
        self.apply(["test_guardrail", second.name])
        self.assertEqual(self.linked(), sorted(["test_guardrail", second.name]))
        self.apply([second.name])
        self.assertEqual(self.linked(), [second.name])
        self.apply([])
        self.assertEqual(self.linked(), [])

    def test_apply_unknown_guardrail(self):
        """Test that applying an LLMClient with an unknown Guardrail fails."""
        with self.assertRaises(SAMBrokerNotFoundError):
            self.apply(["no_such_guardrail"])

    def test_resolve_own_first(self):
        """Test that the user's own Guardrail takes precedence over a shared one of the same name."""
        broker = self.apply()
        self.assertEqual(broker.resolve_guardrail("test_guardrail"), self.guardrail)
        self.assertIsNone(broker.resolve_guardrail("no_such_guardrail"))

    def test_resolve_follows_the_account_tree(self):
        """Test that a Guardrail of another account is found only when that account shares it with this one."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.account.models import Account
        from smarter.apps.core.account.tests.factories import mortal_user_factory

        _, it_account, it_profile = mortal_user_factory()
        shared = self.new_guardrail(f"test_it_guardrail_{self.hash_suffix}", user_profile=it_profile)
        broker = self.apply()
        self.assertIsNone(broker.resolve_guardrail(shared.name))

        # the IT account becomes this account's parent, and shares with its subtree, which includes this account.
        account = Account.objects.get(pk=self.account.pk)
        account.parent = it_account
        account.save()
        self.addCleanup(self.detach, account)
        it_account.share_scope = it_account
        it_account.save()
        self.assertEqual(broker.resolve_guardrail(shared.name), shared)

    def detach(self, account) -> None:
        """Move the account back under the root."""
        account.parent = None
        account.save()

    def test_describe(self):
        """Test that describe() renders spec.guardrails."""
        self.apply()
        response = SAMLLMClientBroker(request=self.request, manifest=self.manifest_data).describe(
            self.request, **self.kwargs
        )
        self.assertEqual(json.loads(response.content)["data"]["spec"]["guardrails"], ["test_guardrail"])

    def test_delete_guardrail_detaches(self):
        """Test that deleting a Guardrail detaches it from the LLMClient."""
        second = self.new_guardrail("test_guardrail_deleted")
        self.apply(["test_guardrail", second.name])
        second.delete()
        self.assertEqual(self.linked(), ["test_guardrail"])
