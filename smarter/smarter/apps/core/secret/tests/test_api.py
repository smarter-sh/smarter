# pylint: disable=wrong-import-position
"""Test the Secret endpoints of the REST api."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse

from .factories import factory_secret_teardown, secret_factory

logger = logging.getSmarterLogger(__name__)


class TestSecretAPIUrls(TestAccountMixin):
    """
    Test that the Secret list and detail endpoints return a Secret's name and description.

    Each test signs in as the account's admin, who owns the Secret that :meth:`setUp` creates and :meth:`tearDown`
    deletes, and calls the endpoint by its url.
    """

    namespace = "api:v1:secret:"

    def setUp(self):
        """Sign in as the account's admin, and create a Secret."""
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.secret = secret_factory(
            user_profile=self.user_profile,
            name=f"TestAccount_{self.hash_suffix}",
            description="Test secret for API testing",
            value="TestSecretValue",
        )

    def tearDown(self):
        """Delete the Secret, and sign out."""

        if self.secret:
            factory_secret_teardown(self.secret)
        if self.client:
            self.client.logout()
        self.client = None  # type: ignore[assignment]  # drops the test client; TestCase types it as a Client
        super().tearDown()

    def test_secret_view(self):
        """The list endpoint returns the Secret's name and description."""
        response = self.client.get(reverse(self.namespace + "secret_list_view"))

        redirect_url = response.get("Location")
        msg = response.content.decode("utf-8") if redirect_url is None else redirect_url
        self.assertEqual(response.status_code, HTTPStatus.OK, msg=msg)

        json_data = response.json()
        logger.info("test_secret_view json_data: %s", json_data)
        if isinstance(json_data, list):
            json_data = json_data[-1]
        self.assertEqual(json_data.get("description"), self.secret.description)
        self.assertEqual(json_data.get("name"), self.secret.name)

    def test_secrets_index_view(self):
        """The detail endpoint returns the Secret's name and description."""
        response = self.client.post(reverse(self.namespace + "secret_view", args=[str(self.secret.id)]))

        redirect_url = response.get("Location")
        msg = response.content.decode("utf-8") if redirect_url is None else redirect_url
        self.assertEqual(response.status_code, HTTPStatus.OK, msg=msg)

        json_data = response.json()
        logger.info("test_secrets_index_view json_data: %s", json_data)

        self.assertIsInstance(json_data, dict)
        self.assertEqual(json_data.get("description"), self.secret.description)
        self.assertEqual(json_data.get("name"), self.secret.name)
