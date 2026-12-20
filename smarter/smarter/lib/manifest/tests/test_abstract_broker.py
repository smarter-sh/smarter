"""
Test the behavior that :class:`smarter.lib.manifest.broker.AbstractBroker` gives every broker.

The concrete broker is SAMGuardrailBroker, which doesn't override orm_instance,
dependencies() or the json responses, so these tests exercise AbstractBroker's.
"""

import os
from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import patch

from django.db.models import QuerySet
from django.utils.crypto import get_random_string

from smarter.apps.account.caching import smarter_cached_objects
from smarter.apps.account.models import Account, Budget, User, UserProfile
from smarter.apps.account.tests.factories import admin_user_factory
from smarter.apps.api.v1.cli.brokers import Brokers
from smarter.apps.api.v1.manifests.enum import SAMKinds, sam_kind_icon
from smarter.apps.connection.models import ApiConnection, SqlConnection
from smarter.apps.customdomain.models import CustomDomain
from smarter.apps.dashboard.resource_detail import resource_detail_url
from smarter.apps.guardrail.manifest.brokers.guardrail import SAMGuardrailBroker
from smarter.apps.guardrail.models import Guardrail
from smarter.apps.llmclient.manifest.brokers.llmclient import SAMLLMClientBroker
from smarter.apps.llmclient.models import (
    LLMClient,
    LLMClientGuardrails,
    LLMClientMCPClients,
)
from smarter.apps.llmhost.models import LLMHost, LLMHostCompute
from smarter.apps.llmtool.models import Extension
from smarter.apps.mcpclient.models import MCPClient
from smarter.apps.mcpclient.tests.base_classes import TestMCPClientQueuedTasksMixin
from smarter.apps.orchestrator.models import Orchestrator, OrchestratorHarness
from smarter.apps.prompt.models import Prompt
from smarter.apps.provider.manifest.brokers.provider import SAMProviderBroker
from smarter.apps.provider.models import Provider
from smarter.apps.proxy.models import Proxy
from smarter.apps.secret.models import Secret
from smarter.apps.secret.tests.factories import secret_factory
from smarter.apps.vectorsearch.models import Vectorsearch
from smarter.apps.vectorstore.models import VectorstoreMeta
from smarter.lib import json
from smarter.lib.drf.models import SmarterAuthToken
from smarter.lib.journal.enum import SmarterJournalCliCommands
from smarter.lib.manifest.broker import (
    AbstractBroker,
    SAMBrokerError,
    SAMBrokerInternalError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMDependencyReference,
    dependents_exist,
)
from smarter.lib.manifest.record_locator import console_url
from smarter.lib.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib.typing import required

HERE = os.path.abspath(os.path.dirname(__file__))
GUARDRAIL_DATA = os.path.join(HERE, "..", "..", "..", "apps", "guardrail", "manifest", "brokers", "tests", "data")
KIND = "Guardrail"


class TestAbstractBroker(TestSAMBrokerBaseClass, TestMCPClientQueuedTasksMixin):
    """Test AbstractBroker's ORM lookups, dependencies, secrets, json responses and helpers."""

    def setUp(self):
        super().setUp()
        self._here = GUARDRAIL_DATA
        self._manifest_filespec = os.path.join(GUARDRAIL_DATA, "guardrail.yaml")
        # a new name for each test: get_cached_object() caches a resource by its name and owner.
        self.name = f"test_abstract_broker_{get_random_string(8).lower()}"
        self.addCleanup(Guardrail.objects.filter(name=self.name).delete)

    @property
    def SAMBrokerClass(self) -> type[SAMGuardrailBroker]:
        return SAMGuardrailBroker

    def create_guardrail(self, user_profile) -> Guardrail:
        return Guardrail.objects.create(
            user_profile=user_profile, name=self.name, description="test", version="1.0.0", stage="both", category="pii"
        )

    def orm_broker(self, user_profile, name=None) -> SAMGuardrailBroker:
        """Return a broker initialized from the ORM, without a request, as dependency_broker() does."""
        return SAMGuardrailBroker(None, name=name or self.name, kind=KIND, user_profile=user_profile)

    def test_orm_instance(self):
        """Test that the broker finds its user's resource, and that it is also its meta instance."""
        guardrail = self.create_guardrail(self.user_profile)
        broker = self.orm_broker(self.user_profile)
        self.assertEqual(broker.orm_instance, guardrail)
        self.assertIs(broker.orm_instance, broker.orm_instance)  # cached
        self.assertEqual(broker.orm_meta_instance, guardrail)

    def test_orm_instance_not_found(self):
        self.assertIsNone(self.orm_broker(self.user_profile, name="not_a_guardrail").orm_instance)

    def test_orm_instance_without_name(self):
        broker = self.orm_broker(self.user_profile)
        broker._name = None  # pylint: disable=protected-access
        self.assertIsNone(broker.orm_instance)

    def test_command_result(self):
        """Test that a command's result identifies the resource by api version, kind and name."""
        result = self.orm_broker(self.user_profile).command_result()
        self.assertEqual(result["kind"], KIND)
        self.assertEqual(result["name"], self.name)

    def test_command_result_without_kind(self):
        """Test that a broker without a kind cannot describe a command's result."""
        broker = self.orm_broker(self.user_profile)
        with patch.object(SAMGuardrailBroker, "kind", new=property(lambda self: None)):
            with self.assertRaises(SAMBrokerInternalError):
                broker.command_result()

    def test_orm_instance_account_admin_fallback(self):
        """Test that a shared resource of the account's admin is found for another user of the account."""
        guardrail = self.create_guardrail(self.user_profile)
        guardrail.sharing = "shared"
        guardrail.save()
        self.assertEqual(self.orm_broker(self.non_admin_user_profile).orm_instance, guardrail)

    def test_orm_instance_platform_fallback(self):
        """Test that a resource of the Smarter platform's admin, e.g. a built-in resource, is found for any user."""
        guardrail = self.create_guardrail(smarter_cached_objects.smarter_admin_user_profile)
        self.assertEqual(self.orm_broker(self.non_admin_user_profile).orm_instance, guardrail)

    def test_equality(self):
        self.create_guardrail(self.user_profile)
        self.assertEqual(self.orm_broker(self.user_profile), self.orm_broker(self.user_profile))
        self.assertNotEqual(self.orm_broker(self.user_profile), self.orm_broker(self.user_profile, name="other"))
        self.assertIs(self.orm_broker(self.user_profile).__eq__("not a broker"), NotImplemented)

    def test_to_json(self):
        guardrail = self.create_guardrail(self.user_profile)
        data = self.orm_broker(self.user_profile).to_json()
        self.assertEqual(data["orm_instance"]["pk"], guardrail.pk)
        self.assertEqual(data["kind"], KIND)

    def test_dependencies(self):
        """Test that a resource that nothing depends on has no dependencies, and can be deleted."""
        self.create_guardrail(self.user_profile)
        broker = self.orm_broker(self.user_profile)
        self.assertEqual(broker.dependencies(), [])
        self.assertEqual(broker.visible_dependencies(), [])
        self.assertEqual(broker.dependencies_status(), [])
        broker.verify_no_dependencies(SmarterJournalCliCommands.DELETE)

    def test_dependency_broker(self):
        """Test that a dependency's broker is built from the ORM, for the resource's own owner."""
        guardrail = self.create_guardrail(self.user_profile)
        broker = self.orm_broker(self.user_profile)
        dependency = broker.dependency_broker(KIND, guardrail)
        self.assertIsInstance(dependency, SAMGuardrailBroker)
        self.assertEqual(dependency.name, self.name)
        self.assertEqual(len(broker.dependency_brokers(KIND, [guardrail, guardrail])), 1)
        with self.assertRaises(SAMBrokerError):
            broker.dependency_broker("NotAKind", guardrail)

    def test_dependency_brokers_of_rows_with_their_own_kinds(self):
        """Test that a kind of None builds each row's broker from the row's own kind, as for plugins."""
        guardrail = self.create_guardrail(self.user_profile)
        row = SimpleNamespace(
            pk=guardrail.pk, kind=SimpleNamespace(value=KIND), name=self.name, user_profile=self.user_profile
        )
        # a stand-in for a row, with the attributes that dependency_brokers() reads
        dependencies = self.orm_broker(self.user_profile).dependency_brokers(None, [row])  # type: ignore[list-item]
        self.assertEqual(len(dependencies), 1)
        self.assertIsInstance(dependencies[0], SAMGuardrailBroker)

    def test_has_dependents(self):
        """Test that has_dependents() and dependencies() agree, before and after an LLMClient uses the Guardrail."""
        guardrail = self.create_guardrail(self.user_profile)
        self.assertIs(SAMGuardrailBroker.has_dependents(guardrail), False)
        self.assertEqual(self.orm_broker(self.user_profile).dependency_brokers_for(guardrail), [])

        llmclient = LLMClient.objects.create(name=self.name, user_profile=self.user_profile)
        self.addCleanup(llmclient.delete)
        LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=guardrail)
        self.assertIs(SAMGuardrailBroker.has_dependents(guardrail), True)
        dependencies = self.orm_broker(self.user_profile).dependencies()
        self.assertEqual([(d.kind, d.name) for d in dependencies], [("LLMClient", self.name)])

    def test_dependency_references_build_no_brokers(self):
        """References give the kind, name and account of each dependent, without building its broker."""
        guardrail = self.create_guardrail(self.user_profile)
        llmclient = LLMClient.objects.create(name=self.name, user_profile=self.user_profile)
        self.addCleanup(llmclient.delete)
        LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=guardrail)
        broker = self.orm_broker(self.user_profile)
        brokers = broker.dependencies()
        with patch.object(broker, "dependency_broker") as dependency_broker:
            references = broker.dependency_references()
        dependency_broker.assert_not_called()
        self.assertEqual([(r.kind, r.name, r.account) for r in references], [("LLMClient", self.name, self.account)])
        self.assertIsInstance(references[0], SAMDependencyReference)
        # the memoized brokers are kept for dependencies().
        self.assertIs(broker.dependencies(), brokers)

    def test_dependency_tree_readable_pks(self):
        """Sibling rows are checked with one query, which agrees with the check of each row."""
        guardrail = self.create_guardrail(self.user_profile)
        broker = self.orm_broker(self.user_profile)
        readable_pks = broker.dependency_tree_readable_pks([guardrail])
        self.assertEqual(readable_pks, {guardrail.pk})
        assert readable_pks is not None
        self.assertEqual(guardrail.pk in readable_pks, broker.dependency_tree_readable(guardrail))
        self.assertIsNone(broker.dependency_tree_readable_pks([]))
        self.assertIsNone(broker.dependency_tree_readable_pks([guardrail, self.account]))

    def test_with_owners(self):
        """A QuerySet of owned rows reads their owners in the same query; anything else is unchanged."""
        rows = Guardrail.objects.filter(user_profile=self.user_profile)
        owned = AbstractBroker.with_owners(rows)
        assert isinstance(owned, QuerySet)
        self.assertIn("user_profile", str(owned.query))
        plain_list = [object()]
        # deliberately not models, which are returned unchanged
        self.assertIs(AbstractBroker.with_owners(plain_list), plain_list)  # type: ignore[arg-type]
        budgets = Budget.objects.all()
        self.assertIs(AbstractBroker.with_owners(budgets), budgets)

    def test_dependency_brokers_for_a_missing_resource(self):
        """Test that a resource that does not exist has no dependencies."""
        self.assertEqual(self.orm_broker(self.user_profile).dependency_brokers_for(None), [])

    def test_dependents_not_implemented(self):
        """Test that a broker that does not implement dependents() says so, rather than having none."""
        guardrail = self.create_guardrail(self.user_profile)
        with self.assertRaises(SAMBrokerNotImplementedError):
            AbstractBroker.dependents(guardrail)
        with self.assertRaises(SAMBrokerNotImplementedError):
            AbstractBroker.has_dependents(guardrail)

    def test_every_broker_implements_dependents(self):
        """Test that every registered broker implements dependents(), which canDelete depends on."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.api.v1.cli.brokers import Brokers

        for kind in Brokers.all_brokers():
            broker_class = Brokers.get_broker(kind)
            with self.subTest(kind=kind):
                self.assertIsNot(
                    broker_class.dependents.__func__,  # type: ignore[union-attr]
                    AbstractBroker.dependents.__func__,  # type: ignore[attr-defined]
                )

    def test_dependents_exist(self):
        """Test that dependents_exist() asks a QuerySet with EXISTS, and reads any other iterable only to its first row."""
        guardrail = self.create_guardrail(self.user_profile)
        self.assertIs(dependents_exist(Guardrail.objects.filter(pk=guardrail.pk)), True)
        self.assertIs(dependents_exist(Guardrail.objects.none()), False)
        self.assertIs(dependents_exist([]), False)
        read = []

        def rows():
            for row in (guardrail, guardrail):
                read.append(row)
                yield row

        self.assertIs(dependents_exist(rows()), True)
        self.assertEqual(len(read), 1)

    def test_get_or_create_secret(self):
        """Test that a secret is created with a value, then found without one."""
        name = "test_abstract_broker_secret"
        self.addCleanup(Secret.objects.filter(user_profile=self.user_profile, name=name).delete)
        broker = self.orm_broker(self.user_profile)
        # a Secret that doesn't exist, and can't be created without a value, is the client's error: a 404.
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.get_or_create_secret(user_profile=self.user_profile, name=name)
        secret = broker.get_or_create_secret(user_profile=self.user_profile, name=name, value="a-value")
        assert secret.description is not None
        self.assertIn("auto generated", secret.description)
        self.assertEqual(broker.get_or_create_secret(user_profile=self.user_profile, name=name), secret)

    def test_schema(self):
        response = self.broker.schema(self.request)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIn("properties", json.loads(response.content)["data"])

    def test_json_error_responses(self):
        """Test the broker's json error responses, and their http statuses."""
        command = SmarterJournalCliCommands.APPLY
        responses = [
            (self.broker.json_response_err_readonly(command), HTTPStatus.FORBIDDEN),
            (self.broker.json_response_err_notimplemented(command), HTTPStatus.NOT_IMPLEMENTED),
            (self.broker.json_response_err_notready(command), HTTPStatus.SERVICE_UNAVAILABLE),
            (self.broker.json_response_err_notfound(command), HTTPStatus.NOT_FOUND),
            (self.broker.json_response_err(command, ValueError("bad")), HTTPStatus.BAD_REQUEST),
        ]
        for response, status in responses:
            with self.subTest(status=status):
                self.assertGreaterEqual(response.status_code, 400)
                self.assertIn("error", json.loads(response.content))

    def test_json_responses_without_request(self):
        broker = self.orm_broker(self.user_profile)
        for method in (
            broker.json_response_err_readonly,
            broker.json_response_err_notimplemented,
            broker.json_response_err_notready,
            broker.json_response_err_notfound,
        ):
            with self.subTest(method=method.__name__):
                with self.assertRaises(SAMBrokerError):
                    method(SmarterJournalCliCommands.APPLY)

    def test_clean_cli_param(self):
        broker = self.orm_broker(self.user_profile)
        self.assertEqual(broker.clean_cli_param(" a name "), "a name")
        self.assertIsNone(broker.clean_cli_param("   "))
        self.assertEqual(broker.clean_cli_param(["first", "second"]), "first")
        self.assertIsNone(broker.clean_cli_param(None))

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

    def llmclient_tree(self, llmclient: LLMClient):
        broker = SAMLLMClientBroker(None, name=llmclient.name, kind="LLMClient", user_profile=self.user_profile)
        return broker.dependency_tree()

    def child(self, node, kind: str):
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
        self.assertEqual(guardrail.name, self.name)
        self.assertTrue(guardrail.recordLocator.startswith("guardrail-"))
        self.assertEqual(guardrail.url, console_url(guardrail.recordLocator))
        self.assertEqual(guardrail.detailUrl, resource_detail_url(guardrail.kind, guardrail.recordLocator))
        self.assertTrue(guardrail.url.startswith("/guardrail/"))
        self.assertEqual(guardrail.children, [])

        mcpclient = self.child(tree, "MCPClient")
        secret = self.child(mcpclient, "Secret")
        self.assertEqual(secret.name, self.name)
        self.assertTrue(secret.url.startswith("/secret/secrets/"))
        self.assertEqual(secret.children, [])

        data = tree.model_dump(mode="json")
        self.assertEqual(
            set(data), {"kind", "icon", "name", "owner", "recordLocator", "url", "detailUrl", "readable", "children"}
        )
        self.assertEqual(tree.icon, sam_kind_icon(SAMKinds.LLM_CLIENT))
        self.assertEqual(guardrail.icon, "shield-tick")
        self.assertEqual(tree.owner, AbstractBroker.dependency_tree_owner(llmclient))
        self.assertIn(self.user_profile.user.username, tree.owner)

    def test_dependency_tree_owner(self):
        """Test that an owner is named by full name and username, or username, and an Extension by its publisher."""
        user = User(username="ada", first_name="Ada", last_name="Lovelace")
        self.assertEqual(
            AbstractBroker.dependency_tree_owner(Guardrail(user_profile=UserProfile(user=user))), "Ada Lovelace (ada)"
        )
        user = User(username="ada")
        self.assertEqual(AbstractBroker.dependency_tree_owner(Guardrail(user_profile=UserProfile(user=user))), "ada")
        self.assertEqual(
            AbstractBroker.dependency_tree_owner(Extension(publisher="The Smarter Project")), "The Smarter Project"
        )
        self.assertIsNone(AbstractBroker.dependency_tree_owner(Extension(publisher="")))
        self.assertIsNone(AbstractBroker.dependency_tree_owner(Budget()))

    def test_dependency_tree_name(self):
        """Test that a resource is named by its name, and an Extension, which has no name, by its slug."""
        self.assertEqual(AbstractBroker.dependency_tree_name(Guardrail(name="pii")), "pii")
        self.assertEqual(AbstractBroker.dependency_tree_name(Extension(slug="weather")), "weather")
        self.assertIsNone(AbstractBroker.dependency_tree_name(Extension(slug="")))
        self.assertIsNone(AbstractBroker.dependency_tree_name(Budget()))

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
        tree = broker.dependency_tree()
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
        self.assertIsNone(self.orm_broker(self.user_profile, name="not_a_guardrail").dependency_tree())

    def test_dependency_tree_of_a_leaf(self):
        """Test that a resource that uses nothing is a tree of one node."""
        self.create_guardrail(self.user_profile)
        tree = self.orm_broker(self.user_profile).dependency_tree()
        assert tree is not None
        self.assertEqual((tree.kind, tree.name, tree.children), (KIND, self.name, []))

    def test_references_not_implemented(self):
        """Test that a broker that does not implement references() says so, rather than using nothing."""
        guardrail = self.create_guardrail(self.user_profile)
        with self.assertRaises(SAMBrokerNotImplementedError):
            AbstractBroker.references(guardrail)

    def test_every_broker_implements_references(self):
        """Test that every registered broker implements references(), which dependency_tree() follows."""
        for kind in Brokers.all_brokers():
            broker_class = Brokers.get_broker(kind)
            with self.subTest(kind=kind):
                self.assertIsNot(
                    broker_class.references.__func__,  # type: ignore[union-attr]
                    AbstractBroker.references.__func__,  # type: ignore[attr-defined]
                )

    def test_references_of_every_kind(self):
        """Test that each kind's references() queries the resources that it refers to, here none."""
        orchestrator = Orchestrator.objects.create(name=self.name, user_profile=self.user_profile)
        self.addCleanup(Orchestrator.objects.filter(pk=orchestrator.pk).delete)
        llmclient = LLMClient.objects.create(name=self.name, user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        OrchestratorHarness.objects.create(orchestrator=orchestrator, llmclient=llmclient)
        instances = {
            SAMKinds.ACCOUNT.value: Account(),
            SAMKinds.API_CONNECTION.value: ApiConnection(),
            SAMKinds.BUDGET.value: Budget(),
            SAMKinds.CUSTOM_DOMAIN.value: CustomDomain(),
            SAMKinds.GUARDRAIL.value: Guardrail(config={"provider": "not_a_provider"}, user_profile=self.user_profile),
            SAMKinds.LLM_HOST.value: LLMHost(),
            SAMKinds.LLM_HOST_COMPUTE.value: LLMHostCompute(),
            SAMKinds.MCP_CLIENT.value: MCPClient(),
            SAMKinds.PROMPT.value: Prompt(),
            SAMKinds.PROVIDER.value: Provider(),
            SAMKinds.PROXY.value: Proxy(),
            SAMKinds.SECRET.value: Secret(),
            SAMKinds.AUTH_TOKEN.value: SmarterAuthToken(),
            SAMKinds.SQL_CONNECTION.value: SqlConnection(),
            SAMKinds.USER.value: User(),
            SAMKinds.VECTORSEARCH.value: Vectorsearch(),
            SAMKinds.VECTORSTORE.value: VectorstoreMeta(),
        }
        for kind, instance in instances.items():
            with self.subTest(kind=kind):
                broker_class = required(Brokers.get_broker(kind), kind)
                references = broker_class.references(instance)
                self.assertEqual([row for _, rows in references for row in rows], [])

        orchestrator_broker_class = required(Brokers.get_broker(SAMKinds.ORCHESTRATOR.value), "Orchestrator")
        orchestrator_references = dict(orchestrator_broker_class.references(orchestrator))
        self.assertEqual(list(orchestrator_references[SAMKinds.LLM_CLIENT.value]), [llmclient])
        guardrail_broker_class = required(Brokers.get_broker(SAMKinds.GUARDRAIL.value), "Guardrail")
        self.assertEqual(guardrail_broker_class.references(Guardrail()), [])

    def test_providers_named(self):
        """Test that a Provider's name is resolved as a prompt resolves it, and that no name is the default Provider."""
        self.assertEqual(list(SAMProviderBroker.providers_named("not_a_provider", self.user_profile)), [])
        default = Provider.objects.filter(is_default=True, is_active=True).order_by("pk").first()
        self.assertEqual(list(SAMProviderBroker.providers_named(None, None)), [default] if default else [])
        if default:
            self.assertEqual(
                list(SAMProviderBroker.providers_named(default.name.upper(), self.user_profile)), [default]
            )
