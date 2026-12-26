"""Test the LLMClient model's billing, domain, mode and readiness properties, and its clone()."""

import warnings
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

from django.urls import get_urlconf, set_urlconf

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.tests.base_classes import GuardrailTestBase
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.tests.base_classes import MCPClientTestBase
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
    platform_staff_profile_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientExtensions,
    LLMClientGuardrails,
    LLMClientMCPClients,
    LLMClientPlugin,
)
from smarter.common.conf import smarter_settings
from smarter.lib.django.validators import SmarterValidator

from .base_classes import (
    TestLLMClientQueuedTasksMixin,
)


class TestLLMClientModel(TestAccountMixin):
    """Test LLMClient's properties, without saving changes that would deploy it."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_llmclient_model_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def test_is_billable_resource(self):
        self.assertTrue(self.llmclient.is_billable_resource)

    def test_tools_receive_end_user(self):
        """An MCPClient that sends the user's id, or any Extension, may answer each user differently."""
        sends, sends_nothing = MagicMock(send_user_id=True), MagicMock(send_user_id=False)
        cases = [
            ([], [], False),
            ([sends_nothing], [], False),
            ([sends_nothing, sends], [], True),
            ([], [MagicMock()], True),
        ]
        for mcpclients, extensions, expected in cases:
            with (
                self.subTest(mcpclients=mcpclients, extensions=extensions),
                patch.object(LLMClientMCPClients, "mcpclients_for", return_value=mcpclients),
                patch.object(LLMClientExtensions, "extensions_for", return_value=extensions),
            ):
                self.assertIs(self.llmclient.tools_receive_end_user(), expected)

    def test_save_invalidates_cache(self):
        """The cached lookups, by id, by owner and by account, find the LLMClient as it was last saved."""
        lookups = (
            {"pk": self.llmclient.pk},
            {"name": self.llmclient.name, "user_profile": self.user_profile},
            {"name": self.llmclient.name, "account": self.account},
        )
        for lookup in lookups:
            self.assertNotEqual(LLMClient.get_cached_object(**lookup).app_name, "Changed")
        self.llmclient.app_name = "Changed"
        self.llmclient.save()
        for lookup in lookups:
            with self.subTest(lookup=list(lookup)):
                self.assertEqual(LLMClient.get_cached_object(**lookup).app_name, "Changed")

    def test_base_api_domain_in_aws(self):
        """
        The base api domain is the environment's api domain as it exists in DNS.

        smarter_settings.environment_api_dns_domain decides it per environment (see
        smarter.common.tests.test_settings_environments), so that the deploy and the delete of an
        LLMClient's A record use the same zone.
        """
        settings = MagicMock(environment_api_dns_domain="alpha.api.example.com")
        with patch("smarter.apps.frontoffice.llmclient.models.llmclient.hosts.smarter_settings", settings):
            self.assertEqual(self.llmclient.base_api_domain, "alpha.api.example.com")

    def test_default_url_is_on_the_platforms_api_domain(self):
        """
        The default url's host is on the platform's api domain, and the default host on its DNS domain.

        In local Docker, they differ: the default url is a localhost url, which the platform answers
        on the computer that runs it, while the default host, in the developers' shared DNS zone,
        is for the A record, the ingress and the certificate.
        """
        account_number = self.llmclient.user_profile.account.account_number
        name = self.llmclient.rfc1034_compliant_name
        url_host = f"{name}.{account_number}.{smarter_settings.environment_api_domain}"
        dns_host = f"{name}.{account_number}.{smarter_settings.environment_api_dns_domain}"
        self.assertEqual(self.llmclient.default_url_host, url_host)
        self.assertEqual(urlparse(self.llmclient.default_url).netloc, url_host)
        self.assertEqual(self.llmclient.default_host, dns_host)

    def test_default_url_in_aws(self):
        """In an AWS environment, the api domain is in DNS, so the default url's host is the default host."""
        settings = MagicMock(
            environment="alpha",
            environment_api_domain="alpha.api.example.com",
            environment_api_dns_domain="alpha.api.example.com",
        )
        with (
            patch("smarter.apps.frontoffice.llmclient.models.llmclient.hosts.smarter_settings", settings),
            patch("smarter.apps.frontoffice.llmclient.models.llmclient.urls.smarter_settings", settings),
        ):
            self.assertEqual(self.llmclient.default_url_host, self.llmclient.default_host)
            self.assertEqual(urlparse(self.llmclient.default_url).netloc, self.llmclient.default_host)
            self.assertTrue(self.llmclient.default_url.startswith("https://"))

    def test_mode_of_the_default_url_and_the_default_host(self):
        """A request to the default url, or to the default host, is in default mode."""
        self.assertEqual(self.llmclient.mode(self.llmclient.default_url), LLMClient.Modes.DEFAULT)
        default_host_url = SmarterValidator.urlify(
            self.llmclient.default_host, environment=smarter_settings.environment
        )
        self.assertEqual(self.llmclient.mode(default_host_url), LLMClient.Modes.DEFAULT)

    def test_mode_of_an_unrelated_url(self):
        """A url that isn't the LLMClient's default, sandbox or custom url is of unknown mode."""
        self.assertEqual(self.llmclient.mode("https://unrelated.example.com/"), LLMClient.Modes.UNKNOWN)
        self.assertEqual(self.llmclient.mode(""), LLMClient.Modes.UNKNOWN)

    def test_ready_needs_deployment(self):
        """Outside the sandbox, a verified and certified LLMClient is ready only once deployed."""
        llmclient = self.llmclient
        llmclient.dns_verification_status = LLMClient.DnsVerificationStatusChoices.VERIFIED
        llmclient.tls_certificate_issuance_status = LLMClient.TlsCertificateIssuanceStatusChoices.ISSUED
        with patch.object(LLMClient, "mode", return_value=LLMClient.Modes.DEFAULT):
            llmclient.deployed = False
            self.assertFalse(llmclient.ready)
            llmclient.deployed = True
            self.assertTrue(llmclient.ready)

    def test_ready_logs_no_warning(self):
        """Reading ready on an LLMClient that isn't deployed yet is not a problem: it logs nothing at WARNING (#1197)."""
        llmclient = self.llmclient
        with patch.object(LLMClient, "mode", return_value=LLMClient.Modes.DEFAULT):
            for dns, tls in (
                (
                    LLMClient.DnsVerificationStatusChoices.NOT_VERIFIED,
                    LLMClient.TlsCertificateIssuanceStatusChoices.ISSUED,
                ),
                (
                    LLMClient.DnsVerificationStatusChoices.VERIFIED,
                    LLMClient.TlsCertificateIssuanceStatusChoices.NO_CERTIFICATE,
                ),
                (LLMClient.DnsVerificationStatusChoices.VERIFIED, LLMClient.TlsCertificateIssuanceStatusChoices.ISSUED),
            ):
                llmclient.dns_verification_status = dns
                llmclient.tls_certificate_issuance_status = tls
                llmclient.deployed = False
                with self.assertNoLogs("smarter.apps.frontoffice.llmclient.models.llmclient", level="WARNING"):
                    self.assertFalse(llmclient.ready)

    def test_urls_on_a_deployed_llmclient_host(self):
        """The console urls build while a deployed LLMClient's urlconf is active, e.g. for its endpoints page."""
        expected = self.console_urls()
        previous = get_urlconf()
        self.addCleanup(set_urlconf, previous)
        set_urlconf("smarter.urls.llmclients")

        self.assertEqual(self.console_urls(), expected)
        self.assertIn(self.llmclient.hashed_id, expected[0])

    def console_urls(self) -> list[str]:
        """The LLMClient's urls that are reversed from the console urlconf."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            return [
                self.llmclient.sandbox_url,
                self.llmclient.manifest_url,
                self.llmclient.url_llmclient,
                self.llmclient.url_chat_config,
                self.llmclient.url_chatapp,
            ]


class TestLLMClientClone(MCPClientTestBase, GuardrailTestBase):
    """
    Test that LLMClient.clone() links the clone to the same plugins, MCPClients, guardrails and extensions.

    The original belongs to the non-admin user. Its plugins, MCPClient and guardrail are theirs,
    so a user of another account may not use them.
    """

    original: LLMClient
    plugins: list[PluginMeta]
    mcpclient_of_owner: MCPClient
    guardrail: Guardrail
    public_extension: Extension
    private_extension: Extension
    outsider: User
    outsider_account: Account
    outsider_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        owner = cls.non_admin_user_profile
        cls.original = LLMClient.objects.create(name=f"test_clone_{cls.hash_suffix}", user_profile=owner)
        cls.plugins = [
            PluginMeta.objects.create(
                name=f"test_clone_plugin_{i}_{cls.hash_suffix}", plugin_class="static", user_profile=owner
            )
            for i in range(2)
        ]
        for plugin in cls.plugins:
            LLMClientPlugin.objects.create(llmclient=cls.original, plugin_meta=plugin)
        cls.mcpclient_of_owner = cls.create_mcpclient(f"test_clone_mcp_{cls.hash_suffix}", user_profile=owner)
        LLMClientMCPClients.objects.create(llmclient=cls.original, mcpclient=cls.mcpclient_of_owner)
        cls.guardrail = cls.create_guardrail(f"test_clone_guardrail_{cls.hash_suffix}", user_profile=owner)
        LLMClientGuardrails.objects.create(llmclient=cls.original, guardrail=cls.guardrail)
        cls.public_extension = Extension.objects.create(
            slug=f"clone-public-{cls.hash_suffix.lower()}", display_name="x"
        )
        cls.private_extension = Extension.objects.create(
            slug=f"clone-private-{cls.hash_suffix.lower()}", display_name="x", all_accounts=False
        )
        cls.private_extension.accounts.add(cls.account)
        for extension in (cls.public_extension, cls.private_extension):
            LLMClientExtensions.objects.create(llmclient=cls.original, extension=extension)
        cls.outsider, cls.outsider_account, cls.outsider_profile = mortal_user_factory()

    @classmethod
    def tearDownClass(cls):
        LLMClient.objects.filter(name__startswith=f"test_clone_{cls.hash_suffix}").delete()
        PluginMeta.objects.filter(pk__in=[plugin.pk for plugin in cls.plugins]).delete()
        Extension.objects.filter(pk__in=[cls.public_extension.pk, cls.private_extension.pk]).delete()
        factory_account_teardown(cls.outsider, cls.outsider_account, cls.outsider_profile)
        super().tearDownClass()

    def links(self, llmclient: LLMClient) -> dict:
        """Return the names of an LLMClient's plugins, MCPClients, guardrails and extensions."""
        return {
            "plugins": sorted(link.plugin_meta.name for link in LLMClientPlugin.objects.filter(llmclient=llmclient)),
            "mcpclients": [link.mcpclient.name for link in LLMClientMCPClients.objects.filter(llmclient=llmclient)],
            "guardrails": [link.guardrail.name for link in LLMClientGuardrails.objects.filter(llmclient=llmclient)],
            "extensions": sorted(extension.slug for extension in LLMClientExtensions.extensions_for(llmclient)),
        }

    def test_clone_for_the_same_owner(self):
        """A clone for the same owner has every link, and the original keeps its own."""
        before = self.links(self.original)
        clone = self.original.clone(new_name=f"test_clone_{self.hash_suffix}_same")
        self.assertEqual(self.links(clone), before)
        self.assertEqual(len(before["plugins"]), 2)
        self.assertEqual(self.links(self.original), before)

    def test_clone_for_another_account(self):
        """A clone for a user of another account is linked only to what that user may use."""
        clone = self.original.clone(
            new_name=f"test_clone_{self.hash_suffix}_outsider", user_profile=self.outsider_profile
        )
        self.assertEqual(clone.user_profile, self.outsider_profile)
        self.assertEqual(
            self.links(clone),
            {"plugins": [], "mcpclients": [], "guardrails": [], "extensions": [self.public_extension.slug]},
        )


class TestLLMClientSaveDeploys(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test that saving a new LLMClient that is deployed queues its deployment, with its id."""

    def test_a_new_deployed_llmclient_is_deployed_with_its_id(self):
        """
        A new LLMClient saved as deployed, e.g. a clone of a deployed one, queues deploy_default_api with its pk.

        The signal was once sent before the save, so the task was queued with None, and the LLMClient was
        never deployed (#1167).
        """
        llmclient = LLMClient.objects.create(
            name=f"test_llmclient_save_deploys_{self.hash_suffix}", user_profile=self.user_profile, deployed=True
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)

        self.assertIsNotNone(llmclient.pk)
        deploy_default_api = self.llmclient_tasks["deploy_default_api"]
        deploy_default_api.delay.assert_called_once_with(llmclient_id=llmclient.pk)

    def test_a_clone_of_a_deployed_llmclient_is_deployed_with_its_id(self):
        """Cloning a deployed LLMClient, as the web console does, queues deploy_default_api with the clone's pk."""
        original = LLMClient.objects.create(
            name=f"test_llmclient_clone_deploys_{self.hash_suffix}", user_profile=self.user_profile, deployed=True
        )
        self.addCleanup(LLMClient.objects.filter(pk=original.pk).delete)
        deploy_default_api = self.llmclient_tasks["deploy_default_api"]
        deploy_default_api.delay.reset_mock()

        clone = original.clone(new_name=f"test_llmclient_clone_deploys_{self.hash_suffix}_clone")
        self.addCleanup(LLMClient.objects.filter(pk=clone.pk).delete)

        self.assertTrue(clone.deployed)
        deploy_default_api.delay.assert_called_once_with(llmclient_id=clone.pk)


class TestLLMClientStaffOnly(TestAccountMixin):
    """Test that a staff-only LLMClient is readable by the platform's staff only."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_llmclient_staff_only_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def readable_by(self, user) -> bool:
        return LLMClient.objects.with_read_permission_for(user).filter(pk=self.llmclient.pk).exists()

    def test_an_llmclient_that_is_not_staff_only(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(sharing=LLMClient.SharingChoices.SHARED)
        self.assertFalse(self.llmclient.staff_only)
        self.assertTrue(self.readable_by(self.admin_user))
        self.assertTrue(self.readable_by(self.non_admin_user))

    def test_hidden_from_everyone_else(self):
        """Even its owner, a superuser of their own account, can't read it unless they are platform staff."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(staff_only=True)
        self.assertTrue(self.admin_user.is_superuser)
        self.assertFalse(self.readable_by(self.admin_user))
        self.assertFalse(self.readable_by(self.non_admin_user))
        profile = platform_staff_profile_factory(self.admin_user)
        self.addCleanup(profile.delete)
        self.assertTrue(self.readable_by(self.admin_user))
        self.assertFalse(self.readable_by(self.non_admin_user))


class TestLLMClientSharing(TestLLMClientQueuedTasksMixin, TestAccountMixin):
    """Test who may see, and manage, a private LLMClient and a shared one."""

    def setUp(self):
        super().setUp()
        self.owner, _, owner_profile = mortal_user_factory(account=self.account)
        self.addCleanup(self.owner.delete)
        self.account_admin, _, admin_profile = mortal_user_factory(account=self.account)
        self.addCleanup(self.account_admin.delete)
        admin_profile.is_account_admin = True
        admin_profile.save()
        self.llmclient = LLMClient.objects.create(
            name=f"test_llmclient_sharing_{self.hash_suffix}", user_profile=owner_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def share(self) -> None:
        self.llmclient.sharing = LLMClient.SharingChoices.SHARED
        self.llmclient.save()

    def readable_by(self, user) -> bool:
        return LLMClient.objects.with_read_permission_for(user).filter(pk=self.llmclient.pk).exists()

    def manageable_by(self, user) -> bool:
        return LLMClient.objects.with_ownership_permission_for(user).filter(pk=self.llmclient.pk).exists()

    def test_a_new_llmclient_is_private(self):
        self.assertEqual(self.llmclient.sharing, LLMClient.SharingChoices.PRIVATE)

    def test_private(self):
        """Only the owner and the platform's superusers see it: not a colleague, nor an account admin."""
        self.assertTrue(self.admin_user.is_superuser)
        cases = {self.owner: True, self.admin_user: True, self.non_admin_user: False, self.account_admin: False}
        for user, expected in cases.items():
            with self.subTest(user=user):
                self.assertEqual(self.readable_by(user), expected)
                self.assertEqual(self.manageable_by(user), expected)

    def test_shared(self):
        """The account's members see it, and its admins manage it."""
        self.share()
        cases = {self.owner: True, self.admin_user: True, self.non_admin_user: False, self.account_admin: True}
        for user, manageable in cases.items():
            with self.subTest(user=user):
                self.assertTrue(self.readable_by(user))
                self.assertEqual(self.manageable_by(user), manageable)

    def test_is_hidden_from(self):
        """An undeployed private LLMClient is hidden from whoever may not read it.

        A deployed or shared one isn't.
        """
        cases = {self.owner: False, self.admin_user: False, self.non_admin_user: True, None: True}
        for user, expected in cases.items():
            with self.subTest(user=user):
                self.assertEqual(self.llmclient.is_hidden_from(user), expected)
        self.llmclient.deployed = True
        self.assertFalse(self.llmclient.is_hidden_from(self.non_admin_user))
        self.llmclient.deployed = False
        self.llmclient.sharing = LLMClient.SharingChoices.SHARED
        self.assertFalse(self.llmclient.is_hidden_from(self.non_admin_user))

    def test_a_clone_of_a_shared_llmclient_is_private(self):
        self.share()
        clone = self.llmclient.clone(new_name=f"clone_{self.hash_suffix}", user_profile=self.non_admin_user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=clone.pk).delete)
        clone.refresh_from_db()
        self.assertEqual(clone.sharing, LLMClient.SharingChoices.PRIVATE)

    def test_default_sharing(self):
        """The Smarter account's LLMClients are shared, and every other account's are private."""
        smarter_profile = smarter_cached_objects.smarter_admin_user_profile
        self.assertEqual(LLMClient.default_sharing(smarter_profile), LLMClient.SharingChoices.SHARED)
        self.assertEqual(LLMClient.default_sharing(self.user_profile), LLMClient.SharingChoices.PRIVATE)
