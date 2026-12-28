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
