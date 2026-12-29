"""
Test the Vectorsearch /api/v1/vectorsearch/ endpoints, :mod:`smarter.apps.backoffice.vectorsearch.api.v1`.

See :class:`smarter.lib.unittest.resource_api.ResourceApiTestMixin`.
"""

from http import HTTPStatus

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.vectorsearch.api.v1.urls import (
    VectorsearchApiV1ReverseViews,
)
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientVectorsearches,
)
from smarter.lib.unittest.resource_api import ResourceApiTestMixin


class TestVectorsearchApi(ResourceApiTestMixin, ApiV1TestBase):
    """Test the Vectorsearch api."""

    resource: Vectorsearch

    model = Vectorsearch
    reverse_names = VectorsearchApiV1ReverseViews
    list_view = VectorsearchApiV1ReverseViews.vectorsearch_list_view
    view_by_hashed_id = VectorsearchApiV1ReverseViews.vectorsearch_view_by_hashed_id
    view_by_id = VectorsearchApiV1ReverseViews.vectorsearch_view_by_id
    default_api_by_hashed_id = VectorsearchApiV1ReverseViews.default_vectorsearch_api_view_by_hashed_id
    id_kwarg = "vectorsearch_id"
    resource_name_prefix = "test_vectorsearch_api"

    provider: Provider
    vectorstore: VectorstoreMeta

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = Provider.objects.create(
            name=f"test_vectorsearch_api_provider_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            base_url="https://api.example.com/v1/",
        )
        cls.vectorstore = VectorstoreMeta.objects.create(
            name=f"test_vectorsearch_api_store_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            embeddings_provider=cls.provider,
        )

    @classmethod
    def tearDownClass(cls):
        Vectorsearch.objects.filter(vectorstore=cls.vectorstore).delete()
        cls.vectorstore.delete()
        cls.provider.delete()
        super().tearDownClass()

    @classmethod
    def create_resource(cls, name: str) -> Vectorsearch:
        return Vectorsearch.objects.create(name=name, user_profile=cls.user_profile, vectorstore=cls.vectorstore)

    def test_list(self):
        super().test_list()

    def test_list_with_api_key(self):
        super().test_list_with_api_key()

    def test_get(self):
        super().test_get()

    def test_get_not_found(self):
        super().test_get_not_found()

    def test_post_invalid(self):
        super().test_post_invalid()

    def test_patch(self):
        super().test_patch()

    def test_patch_is_validated(self):
        """An invalid value is refused, and changes nothing, and the primary key can't be set."""
        url = self.detail_urls()["by hashed id"]
        response = self.api_client.patch(url, data={"k": 0}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
        self.assertIn("k must be a positive integer", response.json()["error"])
        response = self.api_client.patch(url, data={"id": 999999999, "k": 7}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:500])
        self.assertFalse(Vectorsearch.objects.filter(pk=999999999).exists())
        self.assertEqual(Vectorsearch.objects.get(pk=self.resource.pk).k, 7)

    def test_post_is_validated(self):
        """An invalid Vectorsearch is refused, and not created."""
        name = f"{self.resource.name}_invalid"
        data = {
            "name": name,
            "user_profile_id": self.user_profile.pk,
            "vectorstore_id": self.vectorstore.pk,
            "k": 0,
        }
        response = self.api_client.post(self.detail_urls()["by id"], data=data, format="json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
        self.assertIn("k must be a positive integer", response.json()["exception"])
        self.assertFalse(Vectorsearch.objects.filter(name=name).exists())

    def test_delete(self):
        super().test_delete()

    def test_delete_in_use(self):
        """A Vectorsearch that an LLMClient uses is not deleted."""
        llmclient = LLMClient.objects.create(name=f"{self.resource.name}_user", user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        LLMClientVectorsearches.objects.create(llmclient=llmclient, vectorsearch=self.resource)
        response = self.api_client.delete(self.detail_urls()["by hashed id"])
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
        self.assertIn("is used by LLMClients", response.json()["error"])
        self.assertTrue(Vectorsearch.objects.filter(pk=self.resource.pk).exists())

    def test_default_api_get_and_options(self):
        super().test_default_api_get_and_options()
