"""
Test the Orchestrator /api/v1/orchestrator/ endpoints, :mod:`smarter.apps.backoffice.orchestrator.api.v1`.

See :class:`smarter.lib.unittest.resource_api.ResourceApiTestMixin`.
"""

from http import HTTPStatus

from django.urls import NoReverseMatch, reverse

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.orchestrator.api.v1.urls import (
    OrchestratorApiV1ReverseViews,
)
from smarter.apps.backoffice.orchestrator.models import Orchestrator
from smarter.lib.unittest.resource_api import ResourceApiTestMixin


class TestOrchestratorApi(ResourceApiTestMixin, ApiV1TestBase):
    """Test the Orchestrator api."""

    resource: Orchestrator

    model = Orchestrator
    reverse_names = OrchestratorApiV1ReverseViews
    list_view = OrchestratorApiV1ReverseViews.orchestrator_list_view
    view_by_hashed_id = OrchestratorApiV1ReverseViews.orchestrator_view_by_hashed_id
    view_by_id = OrchestratorApiV1ReverseViews.orchestrator_view_by_id
    id_kwarg = "orchestrator_id"
    resource_name_prefix = "test_orchestrator_api"

    @classmethod
    def create_resource(cls, name: str) -> Orchestrator:
        return Orchestrator.objects.create(name=name, user_profile=cls.user_profile)

    def test_api_is_routed(self):
        """Test that the Orchestrator api has a url."""
        try:
            reverse(f"{OrchestratorApiV1ReverseViews.namespace}:{OrchestratorApiV1ReverseViews.orchestrator_list_view}")
        except NoReverseMatch as e:
            self.fail(str(e))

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

    def test_patch_sets_editable_fields_only(self):
        """A key that isn't an editable field is ignored, and an invalid value is a bad request that saves nothing."""
        url = self.detail_urls()["by hashed id"]
        data = {"id": 999999999, "save": "not callable", "description": "patched", "strategy": "parallel"}
        response = self.api_client.patch(url, data=data, format="json")
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:500])
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.description, "patched")
        self.assertEqual(self.resource.strategy, "parallel")
        for invalid in ({"strategy": "no such strategy"}, {"max_iterations": 0}, {"is_active": "perhaps"}):
            with self.subTest(invalid=invalid):
                data = {**invalid, "description": "not saved"}
                response = self.api_client.patch(url, data=data, format="json")
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
                self.resource.refresh_from_db()
                self.assertEqual(self.resource.description, "patched")

    def test_post_of_an_invalid_orchestrator_creates_nothing(self):
        """An Orchestrator that doesn't validate is a bad request, and isn't created."""
        name = f"{self.resource_name_prefix}_{self.hash_suffix}_invalid"
        data = {"name": name, "user_profile_id": self.user_profile.pk, "strategy": "no such strategy"}
        response = self.api_client.post(self.detail_urls()["by hashed id"], data=data, format="json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
        self.assertFalse(Orchestrator.objects.filter(name=name).exists())

    def test_delete(self):
        super().test_delete()

    def test_default_api_get_and_options(self):
        """
        Test that an Orchestrator has no endpoint of its own, unlike an LLMClient.

        A run is started at ``/api/v1/orchestrators/<id>/runs/``.
        """
        resource_url = self.url(self.view_by_hashed_id, hashed_id=self.resource.hashed_id)
        url = f"{resource_url}orchestrator/"
        self.assertEqual(self.api_client.get(url).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(self.api_client.post(url, data={}, format="json").status_code, HTTPStatus.NOT_FOUND)
