"""Test :mod:`smarter.apps.backoffice.console.dependency_tree`, the tree of every resource that a resource uses."""

from unittest.mock import patch

from django.db.models import QuerySet
from django.utils.crypto import get_random_string

from smarter.apps.backoffice.console.console_pages import (
    console_url,
    resource_detail_url,
)
from smarter.apps.backoffice.console.dependency_tree import (
    DependencyTree,
    SAMDependencyTreeNode,
    dependency_tree,
    node_owner,
    with_owners,
)
from smarter.apps.backoffice.guardrail.manifest.brokers.guardrail import (
    SAMGuardrailBroker,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.tests.base_classes import (
    TestMCPClientQueuedTasksMixin,
)
from smarter.apps.core.account.models import Budget, User, UserProfile
from smarter.apps.core.account.tests.factories import admin_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.platform.sam.kinds import SAMKinds, sam_kind_icon
from smarter.apps.core.platform.sam.names import dependent_name
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientGuardrails,
    LLMClientMCPClients,
)

KIND = "Guardrail"


class TestDependencyTree(TestAccountMixin, TestMCPClientQueuedTasksMixin):
    """Test the dependency tree's nodes, what a user may read of them, and the tree of a broker's resource."""

    def setUp(self):
        super().setUp()
        # a new name for each test: get_cached_object() caches a resource by its name and owner.
        self.name = f"test_dependency_tree_{get_random_string(8).lower()}"
        self.addCleanup(Guardrail.objects.filter(name=self.name).delete)

    def create_guardrail(self, user_profile) -> Guardrail:
        return Guardrail.objects.create(
            user_profile=user_profile, name=self.name, description="test", version="1.0.0", stage="both", category="pii"
        )

    def orm_broker(self, user_profile, name=None) -> SAMGuardrailBroker:
        """Return a broker initialized from the ORM, without a request."""
        return SAMGuardrailBroker(None, name=name or self.name, kind=KIND, user_profile=user_profile)

    def test_readable_pks(self):
        """Sibling rows are checked with one query, which agrees with the check of each row."""
        guardrail = self.create_guardrail(self.user_profile)
        tree = DependencyTree(self.user_profile.user)
        readable_pks = tree.readable_pks([guardrail])
        self.assertEqual(readable_pks, {guardrail.pk})
        assert readable_pks is not None
        self.assertEqual(guardrail.pk in readable_pks, tree.readable(guardrail))
        self.assertIsNone(tree.readable_pks([]))
        self.assertIsNone(tree.readable_pks([guardrail, self.account]))

    def test_without_a_user(self):
        """Without a user, e.g. in a management command, every resource is readable."""
        guardrail = self.create_guardrail(self.user_profile)
        tree = DependencyTree(None)
        self.assertIsNone(tree.readable_pks([guardrail]))
        self.assertTrue(tree.readable(guardrail))

    def test_with_owners(self):
        """A QuerySet of owned rows reads their owners in the same query; anything else is unchanged."""
        rows = Guardrail.objects.filter(user_profile=self.user_profile)
        owned = with_owners(rows)
        assert isinstance(owned, QuerySet)
        self.assertIn("user_profile", str(owned.query))
        plain_list = [object()]
        # deliberately not models, which are returned unchanged
        self.assertIs(with_owners(plain_list), plain_list)  # type: ignore[arg-type]
        budgets = Budget.objects.all()
        self.assertIs(with_owners(budgets), budgets)

    def llmclient_with_dependencies(self) -> LLMClient:
        """An LLMClient that uses a Guardrail and an MCPClient, whose credentials are a Secret."""
        guardrail = self.create_guardrail(self.user_profile)
        secret = secret_factory(self.user_profile, self.name, "test", "sk-test")
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        # saving it queues refresh_mcpclient, which TestMCPClientQueuedTasksMixin records.
        mcpclient = MCPClient.objects.create(
            name=self.name,
            user_profile=self.user_profile,
            endpoint_url="https://mcp.example.com/mcp",
            credentials=secret,
        )
        self.addCleanup(MCPClient.objects.filter(pk=mcpclient.pk).delete)
        llmclient = LLMClient.objects.create(name=self.name, user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=guardrail)
        LLMClientMCPClients.objects.create(llmclient=llmclient, mcpclient=mcpclient)
        return llmclient

    def llmclient_tree(self, llmclient: LLMClient) -> SAMDependencyTreeNode:
        """The tree of an LLMClient, as its owner sees it."""
        broker = SAMLLMClientBroker(None, name=llmclient.name, kind="LLMClient", user_profile=self.user_profile)
        tree = dependency_tree(broker)
        assert tree is not None
        return tree

    def child(self, node: SAMDependencyTreeNode, kind: str) -> SAMDependencyTreeNode:
        """The one child of a node of a kind."""
        children = [child for child in node.children if child.kind == kind]
        self.assertEqual(len(children), 1, f"{kind} in {[child.kind for child in node.children]}")
        return children[0]

    def test_dependency_tree(self):
        """Test that an LLMClient's tree has what it uses, and what those use, each with its record locator and url."""
        llmclient = self.llmclient_with_dependencies()
        tree = self.llmclient_tree(llmclient)
        self.assertEqual((tree.kind, tree.name), ("LLMClient", self.name))
        self.assertEqual(tree.recordLocator, llmclient.record_locator)
        self.assertEqual(tree.url, f"/workbench/llm-clients/{llmclient.hashed_id}/manifest/")
        self.assertTrue(tree.readable)

        guardrail = self.child(tree, "Guardrail")
        assert guardrail.recordLocator is not None
        assert guardrail.url is not None
        self.assertEqual(guardrail.name, self.name)
        self.assertTrue(guardrail.recordLocator.startswith("guardrail-"))
        self.assertEqual(guardrail.url, console_url(guardrail.recordLocator))
        self.assertEqual(guardrail.detailUrl, resource_detail_url(guardrail.kind, guardrail.recordLocator))
        self.assertTrue(guardrail.url.startswith("/guardrail/"))
        self.assertEqual(guardrail.children, [])

        mcpclient = self.child(tree, "MCPClient")
        secret = self.child(mcpclient, "Secret")
        assert secret.url is not None
        self.assertEqual(secret.name, self.name)
        self.assertTrue(secret.url.startswith("/secret/secrets/"))
        self.assertEqual(secret.children, [])

        data = tree.model_dump(mode="json")
        self.assertEqual(
            set(data), {"kind", "icon", "name", "owner", "recordLocator", "url", "detailUrl", "readable", "children"}
        )
        self.assertEqual(tree.icon, sam_kind_icon(SAMKinds.LLM_CLIENT))
        self.assertEqual(guardrail.icon, "shield-tick")
        assert tree.owner is not None
        self.assertEqual(tree.owner, node_owner(llmclient))
        self.assertIn(self.user_profile.user.username, tree.owner)

    def test_node_owner(self):
        """Test that an owner is named by full name and username, or username, and an Extension by its publisher."""
        user = User(username="ada", first_name="Ada", last_name="Lovelace")
        self.assertEqual(node_owner(Guardrail(user_profile=UserProfile(user=user))), "Ada Lovelace (ada)")
        user = User(username="ada")
        self.assertEqual(node_owner(Guardrail(user_profile=UserProfile(user=user))), "ada")
        self.assertEqual(node_owner(Extension(publisher="The Smarter Project")), "The Smarter Project")
        self.assertIsNone(node_owner(Extension(publisher="")))
        self.assertIsNone(node_owner(Budget()))

    def test_dependent_name(self):
        """Test that a resource is named by its name, and an Extension, which has no name, by its slug."""
        self.assertEqual(dependent_name(Guardrail(name="pii")), "pii")
        self.assertEqual(dependent_name(Extension(slug="weather")), "weather")
        self.assertIsNone(dependent_name(Extension(slug="")))
        self.assertIsNone(dependent_name(Budget()))

    def test_dependency_tree_hides_what_the_user_may_not_read(self):
        """Test that a resource of another account keeps its kind and record locator, but not its name, url or children."""
        other_user, other_account, other_user_profile = admin_user_factory()
        # not factory_account_teardown(), which deletes every test user profile, this class's too.
        self.addCleanup(other_account.delete)
        self.addCleanup(other_user.delete)
        self.addCleanup(other_user_profile.delete)
        guardrail = self.create_guardrail(other_user_profile)
        llmclient = LLMClient.objects.create(name=self.name, user_profile=self.non_admin_user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=guardrail)

        broker = SAMLLMClientBroker(None, name=self.name, kind="LLMClient", user_profile=self.non_admin_user_profile)
        tree = dependency_tree(broker)
        assert tree is not None
        self.assertTrue(tree.readable)
        node = self.child(tree, "Guardrail")
        self.assertFalse(node.readable)
        self.assertEqual(node.recordLocator, guardrail.record_locator)
        self.assertIsNone(node.name)
        self.assertIsNone(node.url)
        self.assertIsNone(node.detailUrl)
        self.assertEqual(node.children, [])

    def test_dependency_tree_ends_a_cycle(self):
        """Test that a resource that is already its own ancestor is a leaf."""
        llmclient = self.llmclient_with_dependencies()

        def references(cls, instance):  # pylint: disable=unused-argument
            return [("LLMClient", LLMClient.objects.filter(pk=llmclient.pk))]

        with patch.object(SAMGuardrailBroker, "references", classmethod(references)):
            tree = self.llmclient_tree(llmclient)
        again = self.child(self.child(tree, "Guardrail"), "LLMClient")
        self.assertEqual(again.recordLocator, tree.recordLocator)
        self.assertEqual(again.children, [])

    def test_dependency_tree_of_a_missing_resource(self):
        """Test that a resource that does not exist has no tree."""
        self.assertIsNone(dependency_tree(self.orm_broker(self.user_profile, name="not_a_guardrail")))

    def test_dependency_tree_of_a_leaf(self):
        """Test that a resource that uses nothing is a tree of one node."""
        self.create_guardrail(self.user_profile)
        tree = dependency_tree(self.orm_broker(self.user_profile))
        assert tree is not None
        self.assertEqual((tree.kind, tree.name, tree.children), (KIND, self.name, []))
