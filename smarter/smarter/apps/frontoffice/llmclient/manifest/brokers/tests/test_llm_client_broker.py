# pylint: disable=wrong-import-position
"""Test SAMLLMClientBroker."""

import copy
import os

from django.http import HttpRequest
from pydantic_core import ValidationError
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.metadata import (
    SAMLLMClientMetadata,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.model import (
    SAMLLMClient,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec import (
    SAMLLMClientSpec,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config import (
    SAMLLMClientSpecConfig,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientPlugin,
)
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import required

logger = logging.getSmarterLogger(__name__)


class TestSmarterLLMClientBroker(TestSAMBrokerBaseClass, TestLLMClientQueuedTasksMixin):
    """
    Test the Smarter SAMLLMClientBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    token_record: SmarterAuthToken

    def setUp(self):
        """
        Test-level setup.

        Before we delve into the actual unit tests, we need to
        ensure that our test environment is properly configured and that we
        can initialize the precursors for testing the SAMLLMClientBroker.
        """
        super().setUp()
        self._broker_class = SAMLLMClientBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("llm_client.yaml")

    @property
    def ready(self) -> bool:
        """Return True if the broker is ready."""
        if not super().ready:
            return False

        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)

        return True

    @property
    def SAMBrokerClass(self) -> type[SAMLLMClientBroker]:
        """Return the SAMLLMClientBroker class definition for this test."""
        return SAMLLMClientBroker

    @property
    def broker(self) -> SAMLLMClientBroker:
        return super().broker  # type: ignore

    @property
    def manifest(self) -> SAMLLMClient:
        """Return the broker's manifest, which the test manifest always has."""
        return required(self.broker.manifest, "broker.manifest")

    @property
    def llmclient(self) -> LLMClient:
        """Return the broker's LLMClient, which exists once the manifest is applied."""
        return required(self.broker.llmclient, "broker.llmclient")

    def test_setup(self):
        """Verify that setup initialized the broker correctly."""
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMLLMClientBroker)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMLLMClientBroker)
        logger.info("SAMLLMClientBroker initialized successfully for testing.")

    def test_is_valid(self):
        """Test that the is_valid property returns True."""
        self.assertTrue(self.broker.is_valid)

    def test_immutability(self):
        """Test that the broker instance is immutable after initialization."""

        with self.assertRaises(AttributeError):
            # the test checks that the read-only property refuses the assignment.
            self.broker.kind = "NewKind"  # type: ignore[misc]

        with self.assertRaises(ValidationError):
            # the test checks that the frozen model refuses the assignment.
            self.manifest.metadata.name = "NewManifestName"  # type: ignore[misc]

        with self.assertRaises(ValidationError):
            # the test checks that the frozen model refuses the assignment.
            self.manifest.metadata.annotations = {}  # type: ignore[misc]

        with self.assertRaises(ValidationError):
            # the test checks that the frozen model refuses the assignment.
            self.manifest.metadata.tags = []  # type: ignore[misc]

        # test any field in spec.config.prompt
        with self.assertRaises(ValidationError):
            # the test checks that the frozen model refuses the assignment.
            self.manifest.spec.config.prompt.appAssistant = "New Assistant Name"  # type: ignore[misc]

        # test any field in status
        if self.manifest.status:
            with self.assertRaises(ValidationError):
                # the test checks that the frozen model refuses the assignment.
                self.manifest.status.accountNumber = "NewAccountNumber"  # type: ignore[misc]
        else:
            logger.warning("Broker manifest status is None; skipping immutability test for status.")

    def test_ready(self):
        """Test that the test setup is ready."""
        self.assertTrue(self.ready)

    def test_sam_broker_initialization(self):
        """Test that the SAMLLMClientBroker initializes correctly."""
        # Verify that our SAM manifest is capable of initializing the SAM Model.
        metadata = {**required(self.manifest_data["metadata"], "manifest_metadata")}
        logger.info("loading manifest spec: %s", self.manifest_data["spec"])
        SAMLLMClient(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMLLMClientMetadata(**metadata),
            spec=SAMLLMClientSpec(
                config=SAMLLMClientSpecConfig(**required(self.manifest_data["spec"], "manifest_spec")["config"]),
                plugins=[],
                extensions=[],
                apiKey=None,
            ),
        )

    def test_broker_initialization(self):
        """Test that the broker initializes with required properties."""
        broker: SAMLLMClientBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMLLMClientBroker)
        self.assertEqual(broker.kind, "LLMClient")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "LLMClient")

    def test_initialization_from_class(self):
        """Test initialization of SAMLLMClientBroker from class."""
        broker: SAMLLMClientBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMLLMClientBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test to_json method returns JSON serializable output."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the manifest property can initialize the broker and model."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMLLMClientBroker)

    def test_manifest_model_initialization(self):
        """Test that the manifest property can initialize a SAMLLMClient model."""
        sam_account = SAMLLMClient(**self.manifest.model_dump())
        self.assertIsInstance(sam_account, SAMLLMClient)

    def test_formatted_class_name(self):
        """Test formatted_class_name returns a string containing SAMLLMClientBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMLLMClientBroker", name)

    def test_kind_property(self):
        """Test kind property returns 'LLMClient'."""
        self.assertEqual(self.broker.kind, "LLMClient")

    def test_manifest_property(self):
        """Test manifest property returns a SAMLLMClient or None if not ready."""
        try:
            _ = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")

    def test_manifest_to_django_orm(self):
        """Test manifest_to_django_orm returns a dict."""
        if self.broker.manifest:
            orm_dict = self.broker.manifest_to_django_orm()
            self.assertIsInstance(orm_dict, dict)

    def test_django_orm_to_manifest_dict(self):
        """Test django_orm_to_manifest_dict returns a dict or raises if manifest is not set."""
        if self.broker.manifest:
            manifest_dict = self.broker.django_orm_to_manifest_dict()
            self.assertIsInstance(manifest_dict, dict)

    def test_example_manifest(self):
        """
        Test example_manifest method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """
        Test get method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def broker_with_prompt(self, **prompt) -> SAMLLMClientBroker:
        """A broker of the test manifest, with spec.config.prompt changed."""
        json_data = self.manifest_data
        if json_data is None:
            self.fail("The test manifest did not parse.")
        manifest = copy.deepcopy(json_data)
        manifest["spec"]["config"]["prompt"].update(prompt)
        manifest_data = parse_manifest(manifest)
        broker = SAMLLMClientBroker(self.request, manifest=manifest_data)
        return broker

    def test_apply_saves_the_reasoning_effort(self):
        """DefaultReasoningEffort is saved, and described."""
        broker = self.broker_with_prompt(defaultModel="gpt-6-luna", defaultReasoningEffort="high")
        broker.apply(self.request, **self.kwargs)
        llmclient = required(broker.llmclient, "broker.llmclient")
        llmclient.refresh_from_db()
        self.assertEqual(llmclient.default_reasoning_effort, "high")
        described = required(self.broker_with_prompt().django_orm_to_manifest_dict(), "described")
        self.assertEqual(described["spec"]["config"]["prompt"]["defaultReasoningEffort"], "high")

    def broker_with_sharing(self, sharing: str) -> SAMLLMClientBroker:
        """A broker of the test manifest, with a spec.sharing."""
        manifest = copy.deepcopy(required(self.manifest_data, "manifest_data"))
        manifest["spec"]["sharing"] = sharing
        return SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest))

    def test_apply_saves_the_sharing(self):
        """Sharing is saved and described, and a manifest that leaves it out makes the LLMClient private."""
        self.assertNotIn("sharing", required(self.manifest_data, "manifest_data")["spec"])
        self.broker.apply(self.request, **self.kwargs)
        self.assertEqual(LLMClient.objects.get(pk=self.llmclient.pk).sharing, "private")

        self.broker_with_sharing("shared").apply(self.request, **self.kwargs)
        self.assertEqual(LLMClient.objects.get(pk=self.llmclient.pk).sharing, "shared")
        described = required(self.broker_with_prompt().django_orm_to_manifest_dict(), "described")
        self.assertEqual(described["spec"]["sharing"], "shared")

        self.broker_with_prompt().apply(self.request, **self.kwargs)
        self.assertEqual(LLMClient.objects.get(pk=self.llmclient.pk).sharing, "private")

    def test_settings_that_the_model_cant_honor_are_rejected(self):
        """A manifest with settings that its model can never honor is invalid, with the settings to use."""
        with self.assertRaisesRegex(ValidationError, "defaultReasoningEffort: low"):
            broker = self.broker_with_prompt(defaultModel="gpt-6-luna", defaultReasoningEffort="minimal")
            _ = broker.manifest

    def test_an_llmclient_that_its_model_cant_honor_is_described(self):
        """An LLMClient in the database is described as it is, e.g. one that was applied before the check."""
        self.broker.apply(self.request, **self.kwargs)
        LLMClient.objects.filter(pk=self.llmclient.pk).update(
            default_model="gpt-6-luna", default_reasoning_effort="minimal"
        )
        described = required(self.broker_with_prompt().django_orm_to_manifest_dict(), "described")
        self.assertEqual(described["spec"]["config"]["prompt"]["defaultReasoningEffort"], "minimal")

    def test_apply_updates_the_tags_of_an_existing_llmclient(self):
        """
        Test that apply replaces the tags of an LLMClient that already exists with the manifest's.

        apply checked for a ``TaggableManager``, the field, while ``llmclient.tags`` is a
        ``_TaggableManager``, its manager, so it logged a warning and never set the tags.
        """
        self.broker.apply(self.request, **self.kwargs)
        self.llmclient.tags.set(["stale_tag"])
        self.broker.apply(self.request, **self.kwargs)
        self.llmclient.refresh_from_db()
        self.assertEqual(set(self.llmclient.tags.names()), set(self.manifest.metadata.tags or []))

    def apply_to_a_deployed_llmclient(self, broker: SAMLLMClientBroker) -> LLMClient:
        """
        Apply a broker's manifest to the test LLMClient, deployed, and return the LLMClient as saved.

        The deploy and undeploy tasks that a change of deployed queues are recorded by
        TestLLMClientQueuedTasksMixin, so that nothing reaches a worker: only the second apply's are kept.
        """
        self.broker.apply(self.request, **self.kwargs)
        # update(), rather than save(), so that deployed changes without a signal.
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True)
        self.forget_llmclient_tasks()
        broker.apply(self.request, **self.kwargs)
        llmclient = LLMClient.objects.get(pk=self.llmclient.pk)
        return llmclient

    def test_apply_without_deployed_keeps_a_deployed_llmclient_deployed(self):
        """A manifest that leaves out deployed, applied again to a deployed LLMClient, doesn't undeploy it."""
        manifest = copy.deepcopy(required(self.manifest_data, "manifest_data"))
        manifest["spec"]["config"]["prompt"].pop("deployed", None)
        broker = SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest))
        self.assertIsNone(required(broker.manifest, "broker.manifest").spec.config.prompt.deployed)
        llmclient = self.apply_to_a_deployed_llmclient(broker)
        self.assertTrue(llmclient.deployed)
        self.llmclient_tasks["undeploy_default_api"].delay.assert_not_called()

    def test_apply_with_deployed_null_keeps_a_deployed_llmclient_deployed(self):
        """Deployed: null is the same as leaving it out."""
        llmclient = self.apply_to_a_deployed_llmclient(self.broker_with_prompt(deployed=None))
        self.assertTrue(llmclient.deployed)

    def test_apply_with_deployed_false_undeploys(self):
        """Deployed: false, which the test manifest says, undeploys a deployed LLMClient, as smarter undeploy does."""
        llmclient = self.apply_to_a_deployed_llmclient(self.broker_with_prompt(deployed=False))
        self.assertFalse(llmclient.deployed)
        self.llmclient_tasks["undeploy_default_api"].delay.assert_called_once_with(llmclient_id=llmclient.pk)

    def test_apply_without_deployed_creates_an_llmclient_that_is_not_deployed(self):
        """A new LLMClient whose manifest leaves out deployed is not deployed."""
        manifest = copy.deepcopy(required(self.manifest_data, "manifest_data"))
        manifest["spec"]["config"]["prompt"].pop("deployed", None)
        manifest["metadata"]["name"] = f"not_deployed_{self.hash_suffix}"
        broker = SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest))
        broker.apply(self.request, **self.kwargs)
        llmclient = required(broker.llmclient, "broker.llmclient")
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        llmclient.refresh_from_db()
        self.assertFalse(llmclient.deployed)

    def broker_of_a_new_llmclient(self, name: str, **spec) -> SAMLLMClientBroker:
        """A broker of the test manifest under a new name, with spec changed."""
        manifest = copy.deepcopy(required(self.manifest_data, "manifest_data"))
        manifest["metadata"]["name"] = f"{name}_{self.hash_suffix}"
        manifest["spec"].update(spec)
        broker = SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest))
        self.addCleanup(LLMClient.objects.filter(user_profile=self.user_profile, name=broker.name).delete)
        return broker

    def assert_failed_apply_leaves_no_llmclient(self, broker: SAMLLMClientBroker, message: str):
        """Apply fails with a 404, logs no error, and doesn't leave the new LLMClient behind."""
        with self.assertNoLogs("smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient", level="ERROR"):
            with self.assertRaisesRegex(SAMBrokerNotFoundError, message):
                broker.apply(self.request, **self.kwargs)
        self.assertFalse(LLMClient.objects.filter(user_profile=self.user_profile, name=broker.name).exists())
        self.assertIsNone(broker.llmclient)

    def test_apply_of_a_new_llmclient_with_a_plugin_that_does_not_exist(self):
        """A new LLMClient whose manifest names a Plugin that doesn't exist isn't created."""
        broker = self.broker_of_a_new_llmclient("missing_plugin", plugins=["no_such_plugin"])
        self.assert_failed_apply_leaves_no_llmclient(broker, "Plugin no_such_plugin not found, or not shared")

    def plugin(self, user_profile: UserProfile, name: str) -> PluginMeta:
        """A Plugin that the test deletes afterwards."""
        plugin_meta = PluginMeta.objects.create(
            name=name,
            description="A plugin for the LLMClient broker's tests.",
            plugin_class="static",
            version="1.0.0",
            user_profile=user_profile,
        )
        self.addCleanup(PluginMeta.objects.filter(pk=plugin_meta.pk).delete)
        return plugin_meta

    def attached_plugins(self, broker: SAMLLMClientBroker) -> list[PluginMeta]:
        """The Plugins that apply attached to the broker's LLMClient."""
        llmclient = required(broker.llmclient, "broker.llmclient")
        links = LLMClientPlugin.objects.filter(llmclient=llmclient).select_related("plugin_meta")
        return [link.plugin_meta for link in links]

    def test_apply_attaches_a_plugin_of_the_smarter_admin(self):
        """A Plugin of the Smarter admin user, e.g. Stackademy's, is shared with every account, so a student may attach it."""
        name = f"shared_plugin_{self.hash_suffix}"
        admin_plugin = self.plugin(get_cached_smarter_admin_user_profile(), name)
        self.assertNotEqual(self.user_profile.account_id, admin_plugin.user_profile.account_id)  # type: ignore[attr-defined]
        broker = self.broker_of_a_new_llmclient("shared_plugin", plugins=[name])
        broker.apply(self.request, **self.kwargs)
        self.assertEqual(self.attached_plugins(broker), [admin_plugin])

    def test_apply_prefers_the_users_own_plugin(self):
        """The user's own Plugin wins over the Smarter admin's Plugin of the same name."""
        name = f"own_plugin_{self.hash_suffix}"
        self.plugin(get_cached_smarter_admin_user_profile(), name)
        own_plugin = self.plugin(self.user_profile, name)
        broker = self.broker_of_a_new_llmclient("own_plugin", plugins=[name])
        broker.apply(self.request, **self.kwargs)
        self.assertEqual(self.attached_plugins(broker), [own_plugin])

    def test_apply_of_a_plugin_that_is_not_shared(self):
        """Another account's Plugin, which it doesn't share, is not found."""
        name = f"private_plugin_{self.hash_suffix}"
        other_user, other_account, other_profile = mortal_user_factory()
        self.addCleanup(Account.objects.filter(pk=other_account.pk).delete)
        self.addCleanup(User.objects.filter(pk=other_user.pk).delete)
        self.addCleanup(UserProfile.objects.filter(pk=other_profile.pk).delete)
        self.plugin(other_profile, name)
        broker = self.broker_of_a_new_llmclient("private_plugin", plugins=[name])
        self.assert_failed_apply_leaves_no_llmclient(broker, f"Plugin {name} not found, or not shared")

    def test_apply_of_a_new_llmclient_with_an_api_key_that_does_not_exist(self):
        """A new LLMClient whose manifest names an API Key that doesn't exist isn't created."""
        broker = self.broker_of_a_new_llmclient("missing_api_key", apiKey="no_such_api_key")
        self.assert_failed_apply_leaves_no_llmclient(broker, "API Key no_such_api_key not found")

    def reapply(self, broker: SAMLLMClientBroker, **spec) -> SAMLLMClientBroker:
        """Apply a broker's manifest again with a new broker, with spec changed.

        None as ``apiKey`` stays null.
        """
        manifest = copy.deepcopy(required(broker.manifest_data, "manifest_data"))
        manifest["spec"].update(spec)
        again = SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest))
        again.apply(self.request, **self.kwargs)
        return again

    def test_apply_with_a_null_api_key_detaches_it(self):
        """A manifest that says apiKey: null detaches the API key, and one that omits it keeps it."""
        broker = self.broker_of_a_new_llmclient("null_api_key", apiKey=self.token_record.name)
        broker.apply(self.request, **self.kwargs)
        attached = LLMClientAPIKey.objects.filter(llmclient=required(broker.llmclient, "broker.llmclient"))
        self.assertEqual(attached.get().api_key, self.token_record)

        manifest = copy.deepcopy(required(broker.manifest_data, "manifest_data"))
        manifest["spec"].pop("apiKey")
        SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest)).apply(self.request, **self.kwargs)
        self.assertTrue(attached.exists())

        self.reapply(broker, apiKey=None)
        self.assertFalse(attached.exists())

    def test_apply_links_the_plugin_that_the_name_now_means(self):
        """When the user creates a Plugin with the name of a shared one, the next apply links the user's own."""
        name = f"relinked_plugin_{self.hash_suffix}"
        self.plugin(get_cached_smarter_admin_user_profile(), name)
        broker = self.broker_of_a_new_llmclient("relinked_plugin", plugins=[name])
        broker.apply(self.request, **self.kwargs)
        own_plugin = self.plugin(self.user_profile, name)
        again = self.reapply(broker)
        self.assertEqual(self.attached_plugins(again), [own_plugin])

    def test_an_unchanged_apply_keeps_the_links(self):
        """The link to a Plugin, even one that the manifest names in camelCase, isn't deleted and created again."""
        self.plugin(self.user_profile, f"kept_plugin_{self.hash_suffix}")
        broker = self.broker_of_a_new_llmclient("kept_plugin", plugins=[f"keptPlugin_{self.hash_suffix}"])
        broker.apply(self.request, **self.kwargs)
        links = LLMClientPlugin.objects.filter(llmclient=required(broker.llmclient, "broker.llmclient"))
        link_id = links.get().pk
        self.reapply(broker)
        self.assertEqual(links.get().pk, link_id)

    def test_describe_of_an_llmclient_with_a_custom_domain(self):
        """An LLMClient that has a custom domain can be described, more than once."""
        domain = CustomDomain.objects.create(
            user_profile=self.user_profile,
            aws_hosted_zone_id="ZDESCRIBE",
            domain_name=f"describe-{self.hash_suffix}.example.com".lower(),
        )
        self.addCleanup(CustomDomain.objects.filter(pk=domain.pk).delete)
        broker = self.broker_of_a_new_llmclient("custom_domain")
        broker.apply(self.request, **self.kwargs)
        llmclient = required(broker.llmclient, "broker.llmclient")
        LLMClient.objects.filter(pk=llmclient.pk).update(custom_domain=domain)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).update, custom_domain=None)
        reader = SAMLLMClientBroker(self.request, name=llmclient.name)
        for _ in range(2):
            response = reader.describe(self.request, name=llmclient.name)
            self.assertEqual(response.status_code, 200, response.content[:300])
            self.assertIsInstance(reader.manifest, SAMLLMClient)

    def test_failed_apply_of_an_existing_llmclient_keeps_it_unchanged(self):
        """A failed apply of an existing LLMClient rolls back its changed fields, and keeps the LLMClient."""
        broker = self.broker_of_a_new_llmclient("existing")
        broker.apply(self.request, **self.kwargs)
        llmclient = required(broker.llmclient, "broker.llmclient")
        description = llmclient.description
        manifest = copy.deepcopy(required(broker.manifest_data, "manifest_data"))
        manifest["metadata"]["description"] = "changed by an apply that fails"
        manifest["spec"]["plugins"] = ["no_such_plugin"]
        failing_broker = SAMLLMClientBroker(self.request, manifest=parse_manifest(manifest))
        with self.assertRaises(SAMBrokerNotFoundError):
            failing_broker.apply(self.request, **self.kwargs)
        llmclient.refresh_from_db()
        self.assertEqual(llmclient.description, description)
        # the broker forgot the instance whose description the rollback undid, and reads it again.
        reread = required(failing_broker.llmclient, "failing_broker.llmclient")
        self.assertEqual(reread.description, description)

    def test_apply(self):
        """
        Test apply method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)

        # self.manifest.metadata.tags is a list of strings.
        # verify that account.tags (TaggableManager) contains the same tags.
        manifest_tags = set(self.manifest.metadata.tags or [])
        django_orm_tags = None
        if isinstance(self.llmclient.tags, (TaggableManager, _TaggableManager)):
            django_orm_tags = set(self.llmclient.tags_list) if self.llmclient.tags else set()
        elif isinstance(self.llmclient.tags, set):
            django_orm_tags = self.llmclient.tags
        elif isinstance(self.llmclient.tags, list):
            django_orm_tags = set(self.llmclient.tags)
        else:
            self.fail(f"llmclient.tags is of unexpected type: {type(self.llmclient.tags)}")
        self.assertEqual(manifest_tags, django_orm_tags)

        # self.manifest.metadata.annotations is a map of keys to string values.
        # verify that plugin.annotations holds the same annotations.
        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        manifest_annotations = sort_annotations(self.manifest.metadata.annotations or [])
        llmclient_annotations = sort_annotations(self.llmclient.annotations or [])
        self.assertEqual(
            manifest_annotations,
            llmclient_annotations,
            f"LLMClient annotations do not match manifest annotations. manifest: {manifest_annotations}, llmclient: {llmclient_annotations}",
        )

        # self.manifest.spec.extensions is a list of slugs or None.
        # verify that broker.extensions List[str] contains the same slugs.
        manifest_extensions = set(self.manifest.spec.extensions or [])
        django_orm_extensions = set()
        if isinstance(self.broker.extensions, list):
            django_orm_extensions = set(self.broker.extensions)
        elif self.broker.extensions is not None:
            self.fail(f"broker.extensions is of unexpected type: {type(self.broker.extensions)}")
        self.assertEqual(manifest_extensions, django_orm_extensions)

        # self.manifest.spec.plugins is a list of strings or None.
        # verify that llmclient.plugins List[str] contains the same plugins.
        manifest_plugins = set(self.manifest.spec.plugins or [])
        django_orm_plugins = set()
        if isinstance(self.broker.plugins, list):
            django_orm_plugins = set(self.broker.plugins)
        elif self.broker.plugins is not None:
            self.fail(f"broker.plugins is of unexpected type: {type(self.broker.plugins)}")
        self.assertEqual(manifest_plugins, django_orm_plugins)

        self.assertEqual(
            self.manifest.metadata.name,
            self.llmclient.name,
            f"LLMClient name does not match manifest name. manifest: {self.manifest.metadata.name}, llmclient: {self.llmclient.name}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.subdomain,
            self.llmclient.subdomain,
            f"LLMClient subdomain does not match manifest subdomain. manifest: {self.manifest.spec.config.prompt.subdomain}, llmclient: {self.llmclient.subdomain}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.customDomain,
            self.llmclient.custom_domain,
            f"LLMClient customDomain does not match manifest customDomain. manifest: {self.manifest.spec.config.prompt.customDomain}, llmclient: {self.llmclient.custom_domain}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.provider,
            self.llmclient.provider,
            f"LLMClient provider does not match manifest provider. manifest: {self.manifest.spec.config.prompt.provider}, llmclient: {self.llmclient.provider}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.defaultModel,
            self.llmclient.default_model,
            f"LLMClient defaultModel does not match manifest defaultModel. manifest: {self.manifest.spec.config.prompt.defaultModel}, llmclient: {self.llmclient.default_model}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.defaultSystemRole,
            self.llmclient.default_system_role,
            f"LLMClient defaultSystemRole does not match manifest defaultSystemRole. manifest: {self.manifest.spec.config.prompt.defaultSystemRole}, llmclient: {self.llmclient.default_system_role}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.defaultTemperature,
            self.llmclient.default_temperature,
            f"LLMClient defaultTemperature does not match manifest defaultTemperature. manifest: {self.manifest.spec.config.prompt.defaultTemperature}, llmclient: {self.llmclient.default_temperature}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.defaultMaxTokens,
            self.llmclient.default_max_tokens,
            f"LLMClient defaultMaxTokens does not match manifest defaultMaxTokens. manifest: {self.manifest.spec.config.prompt.defaultMaxTokens}, llmclient: {self.llmclient.default_max_tokens}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appName,
            self.llmclient.app_name,
            f"LLMClient appName does not match manifest appName. manifest: {self.manifest.spec.config.prompt.appName}, llmclient: {self.llmclient.app_name}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appAssistant,
            self.llmclient.app_assistant,
            f"LLMClient appAssistant does not match manifest appAssistant. manifest: {self.manifest.spec.config.prompt.appAssistant}, llmclient: {self.llmclient.app_assistant}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appWelcomeMessage,
            self.llmclient.app_welcome_message,
            f"LLMClient appWelcomeMessage does not match manifest appWelcomeMessage. manifest: {self.manifest.spec.config.prompt.appWelcomeMessage}, llmclient: {self.llmclient.app_welcome_message}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appExamplePrompts,
            self.llmclient.app_example_prompts,
            f"LLMClient appExamplePrompts does not match manifest appExamplePrompts. manifest: {self.manifest.spec.config.prompt.appExamplePrompts}, llmclient: {self.llmclient.app_example_prompts}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appPlaceholder,
            self.llmclient.app_placeholder,
            f"LLMClient appPlaceholder does not match manifest appPlaceholder. manifest: {self.manifest.spec.config.prompt.appPlaceholder}, llmclient: {self.llmclient.app_placeholder}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appInfoUrl,
            self.llmclient.app_info_url,
            f"LLMClient appInfoUrl does not match manifest appInfoUrl. manifest: {self.manifest.spec.config.prompt.appInfoUrl}, llmclient: {self.llmclient.app_info_url}",
        )
        manifest_styles = self.manifest.spec.config.styles
        self.assertEqual(
            manifest_styles.model_dump(mode="json", exclude_none=True) if manifest_styles else {},
            self.llmclient.styles,
            f"LLMClient styles do not match manifest styles. manifest: {manifest_styles}, llmclient: {self.llmclient.styles}",
        )
        self.assertEqual(
            self.manifest.spec.config.prompt.appFileAttachment,
            self.llmclient.app_file_attachment,
            f"LLMClient appFileAttachment does not match manifest appFileAttachment. manifest: {self.manifest.spec.config.prompt.appFileAttachment}, llmclient: {self.llmclient.app_file_attachment}",
        )
        self.assertEqual(self.llmclient.allowed_origins, ["https://www.example.com", "http://localhost:5173"])

    def test_describe_round_trips_allowed_origins(self):
        """Test that describe returns the allowedOrigins that apply saved, so that its output can be applied again."""
        self.broker.apply(self.request, **self.kwargs)
        manifest = json.loads(self.broker.describe(self.request, **self.kwargs).content)["data"]
        self.assertEqual(
            manifest["spec"]["config"]["prompt"]["allowedOrigins"], ["https://www.example.com", "http://localhost:5173"]
        )

    def test_describe_round_trips_styles(self):
        """Test that describe returns the styles that apply saved, with their camelCase keys."""
        self.broker.apply(self.request, **self.kwargs)
        manifest = json.loads(self.broker.describe(self.request, **self.kwargs).content)["data"]
        styles = manifest["spec"]["config"]["styles"]
        self.assertEqual(styles["appLogoUrl"], "https://cdn.smarter.sh/images/logo/smarter-crop.png")
        self.assertEqual(styles["googleFont"], "Fredoka")
        self.assertEqual(styles["conversationHeader"]["backgroundColor"], "#1b1f3b")
        self.assertEqual(
            styles["outgoingMessage"],
            {"backgroundColor": "tomato", "color": "#fff", "borderColor": None, "linkColor": None},
        )
        self.assertNotIn("appLogoUrl", manifest["spec"]["config"]["prompt"])

    def test_describe_round_trips_the_api_key_name(self):
        """Test that describe returns the name of the LLMClient's API key, which apply looks it up by."""
        self.broker.apply(self.request, **self.kwargs)
        llmclient_api_key = LLMClientAPIKey.objects.create(llmclient=self.llmclient, api_key=self.token_record)
        self.addCleanup(llmclient_api_key.delete)
        manifest = json.loads(self.broker.describe(self.request, **self.kwargs).content)["data"]
        self.assertEqual(manifest["spec"]["apiKey"], self.token_record.name)

    def test_describe(self):
        """
        Stub: test describe method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.describe(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())

    def test_delete(self):
        """Stub: test delete method."""

    def test_deploy(self):
        """
        Test deploy method.

        Verify that it returns a SmarterJournaledJsonResponse
        with expected structure.

        (see user broker test for details)
        """
        response = self.broker.deploy(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        self.assertTrue(self.llmclient.deployed)
        self.assertEqual(json.loads(response.content)["metadata"]["command"], "deploy")

    def test_undeploy(self):
        """
        Test undeploy method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """

        response = self.broker.undeploy(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        self.assertFalse(self.llmclient.deployed)
        # journaled as an undeploy, not a deploy.
        self.assertEqual(json.loads(response.content)["metadata"]["command"], "undeploy")

    def test_chat_not_implemented(self):
        """Test prompt method raises not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def not_found_broker(self) -> SAMLLMClientBroker:
        """Return a broker, without a manifest, for an LLMClient that does not exist."""
        broker = SAMLLMClientBroker(request=self.request, name="no_such_llmclient")
        self.assertIsNone(broker.llmclient)
        return broker

    def test_delete_not_found(self):
        """Test that delete() raises not found for an LLMClient that does not exist."""
        broker = self.not_found_broker()
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.delete(self.request, **self.kwargs)
        self.assertFalse(LLMClient.objects.filter(name="no_such_llmclient").exists())

    def test_describe_not_found(self):
        """Test that describe() raises not found for an LLMClient that does not exist."""
        broker = self.not_found_broker()
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.describe(self.request, **self.kwargs)
        self.assertFalse(LLMClient.objects.filter(name="no_such_llmclient").exists())

    def test_logs_not_implemented(self):
        """Test that logs raises not implemented, rather than answering with empty logs (#1163)."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)
