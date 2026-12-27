"""
Test the web console's CustomDomain list, and the API that lists, clones, renames and deletes custom domains.

:class:`smarter.tests.resource_views.ResourceViewsTestMixin` provides most of the tests.
"""

from http import HTTPStatus

from smarter.apps.backoffice.console.context_processors import sidebar_context
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.api.web.urls import CustomDomainApiWebReverseNames
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.apps.core.customdomain.urls import CustomDomainReverseNames
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.tests.resource_views import ResourceViewsTestMixin


class TestCustomDomainViews(ResourceViewsTestMixin, TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """
    Test the CustomDomain list page, its API, and what a listed custom domain includes.

    :class:`~smarter.tests.resource_views.ResourceViewsTestMixin` provides the tests that every kind of resource shares,
    on the CustomDomain that :meth:`create_resource` creates. This class adds what is specific to a domain: the list
    includes the LLMClient that uses it and its DNS records, it can't be deleted while an LLMClient uses it, and one
    that is shared is listed for the account's other users.

    The CustomDomains and LLMClients are real rows. The LLMClient tasks are recorded, not sent.
    """

    model = CustomDomain
    reverse_names = CustomDomainReverseNames  # pyright: ignore[reportAssignmentType]
    web_reverse_names = CustomDomainApiWebReverseNames  # pyright: ignore[reportAssignmentType]
    id_kwarg = "custom_domain_id"
    resource_name_prefix = "test_custom_domain_views"

    @classmethod
    def create_resource(cls, name: str) -> CustomDomain:
        return CustomDomain.objects.create(
            sharing="shared",
            name=name,
            user_profile=cls.user_profile,
            domain_name=f"{name.replace('_', '-')}.example.com",
        )

    def test_clone(self):
        super().test_clone()

    def test_clone_keeps_the_verification_only_in_the_account(self):
        """A clone is as verified as the original in the same account, and unregistered in another account."""
        custom_domain = self.throwaway("verified")
        assert isinstance(custom_domain, CustomDomain)
        custom_domain.aws_hosted_zone_id = "ZVERIFIED"
        custom_domain.save()
        custom_domain.set_verification_status(CustomDomain.VerificationStatusChoices.VERIFIED)

        own_clone = custom_domain.clone(new_name=f"{custom_domain.name}_own", user_profile=self.non_admin_user_profile)
        self.assertTrue(own_clone.is_verified)
        self.assertEqual(own_clone.aws_hosted_zone_id, "ZVERIFIED")

        other_profile = smarter_cached_objects.smarter_admin_user_profile
        other_clone = custom_domain.clone(new_name=f"{custom_domain.name}_other", user_profile=other_profile)
        other_clone.refresh_from_db()
        self.assertFalse(other_clone.is_verified)
        self.assertIsNone(other_clone.verified_at)
        self.assertEqual(other_clone.aws_hosted_zone_id, "")

    def test_delete(self):
        super().test_delete()

    def test_rename(self):
        super().test_rename()

    def test_list_page_path(self):
        """The list page is at ``/customdomain/``."""
        self.assertEqual(self.url("listview"), "/customdomain/")

    def test_web_api_paths(self):
        """The list page's endpoints are under ``/api/web/customdomain/``."""
        self.assertEqual(self.web_url("listview_all"), "/api/web/customdomain/listview/")
        self.assertEqual(self.web_url("listview", ownership_filter="owned"), "/api/web/customdomain/listview/owned/")
        self.assertEqual(self.web_id_url("clone", 1, new_name="x"), "/api/web/customdomain/clone/1/x/")
        self.assertEqual(self.web_id_url("rename", 1, new_name="x"), "/api/web/customdomain/rename/1/x/")
        self.assertEqual(self.web_id_url("delete", 1), "/api/web/customdomain/delete/1/")

    def test_sidebar_links_to_the_list_page(self):
        self.assertEqual(sidebar_context()["sidebar"]["custom_domains"], self.url("listview"))

    def test_shared_with_the_account(self):
        """The admin's shared custom domain is listed for another user of the account, as shared and not as owned."""
        self.client.force_login(self.non_admin_user)
        self.assertNotIn(self.resource.name, self.listed("owned"))
        self.assertIn(self.resource.name, self.listed("shared"))

    def test_list_api_reports_llmclient_and_dns_records(self):
        """A listed custom domain includes its LLMClient and its DNS records, and can't be deleted while in use."""
        custom_domain = self.throwaway("in_use")
        assert isinstance(custom_domain, CustomDomain)
        CustomDomainDNS.objects.create(
            custom_domain=custom_domain, record_name=custom_domain.domain_name, record_type="NS", record_value="ns-1"
        )
        llmclient = LLMClient.objects.create(name=f"{custom_domain.name}_llmclient", user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        # update(), rather than save(), which sends llmclient signals.
        LLMClient.objects.filter(pk=llmclient.pk).update(custom_domain=custom_domain)

        objects = self.post(self.web_url("listview_all") + "?page_size=100")["objects"]
        listed = next(item for item in objects if item["name"] == custom_domain.name)
        self.assertEqual(listed["domainName"], custom_domain.domain_name)
        self.assertEqual(listed["llmclient"]["name"], llmclient.name)
        self.assertEqual(listed["dnsRecords"][0]["type"], "NS")
        self.assertIn(custom_domain.hashed_id, listed["manifestUrl"])
        self.assertFalse(listed["canDelete"])
        self.assertEqual(listed["verificationStatus"], "Not Verified")
        self.assertIsNone(listed["verifiedAt"])

        # an llmclient that uses it would be deleted with it, so it cannot be deleted.
        self.post(self.web_id_url("delete", custom_domain.pk), status=HTTPStatus.BAD_REQUEST)
        self.assertTrue(CustomDomain.objects.filter(pk=custom_domain.pk).exists())
        self.assertTrue(LLMClient.objects.filter(pk=llmclient.pk).exists())

    def test_can_delete(self):
        objects = self.post(self.web_url("listview_all") + "?page_size=100")["objects"]
        listed = next(item for item in objects if item["name"] == self.resource.name)
        self.assertTrue(listed["canDelete"])
