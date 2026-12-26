# pylint: disable=wrong-import-position
"""Test the REST API's endpoint that creates several users in one request, BatchCreateUsersView."""

import os
from http import HTTPStatus
from unittest.mock import patch

from django.test import Client

from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.backoffice.api.v1.const import namespace as account_api_v1_namespace
from smarter.apps.core.account.api.v1.urls import AccountAPINamespaces
from smarter.apps.core.account.api.v1.views.batch_create_users import (
    BatchCreateUsersResponseModel,
    BatchCreateUsersView,
    BatchModel,
)
from smarter.apps.core.account.const import namespace as account_namespace
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import json, logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches

namespace = ":".join([api_namespace, account_api_v1_namespace, account_namespace])
HERE = os.path.abspath(os.path.dirname(__file__))

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


class TestUrls(TestAccountMixin):
    """
    Test that a POST creates every user of a batch in one account, and that no response contains a password.

    The batch is ``data/batch_users.json``, and :meth:`setUp` creates the account that it names and signs in the admin
    user. A user who can't be created gets a fixed error message, and the rest of the batch is still processed. An
    invalid body is a 400 that names the invalid field without its value, and every method except POST is refused.
    """

    def setUp(self):
        """Set up test fixtures."""
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.batch_data = self.get_readonly_json_file(os.path.join(HERE, "data/batch_users.json"))
        self.batch_model = BatchModel(**self.batch_data)  # type: ignore
        self.batch_account = Account.objects.create(account_number=self.batch_model.account_number)
        self.url = reverse(namespace + ":" + AccountAPINamespaces.batch_create_users)
        logger.debug("Created test batch account with account number: %s", self.batch_account.account_number)

    def tearDown(self):
        """Tear down test fixtures."""
        for user_profile in UserProfile.objects.filter(account=self.batch_account):
            user = user_profile.user
            user_profile.delete()
            user.delete()
        self.batch_account.delete()
        logger.debug("Deleted test batch account and associated users and user_profile records")
        super().tearDown()

    def test_batch_create_users(self):
        """A valid batch is a 200 with a JSON object."""
        logger.debug(
            "Testing batch user creation with url: %s and data: %s", self.url, logging.SmarterFormattedText.text(self.batch_data)  # type: ignore
        )
        data = json.dumps(self.batch_data)
        logger.debug("calling self.client.post with data: %s", logging.SmarterFormattedText.text(data))
        response = self.client.post(self.url, data=data, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIsInstance(response.json(), dict)

        logger.debug("response: %s", logging.SmarterFormattedText.text(response.json()))

        batch_response_model = BatchCreateUsersResponseModel(**response.json())

        # test that all users were created.
        for user in self.batch_model.users:
            try:
                user_orm = User.objects.get(username=user.username)
                user_profile = UserProfile.objects.get(user=user_orm)
                self.assertEqual(user_profile.account.account_number, self.batch_model.account_number)
            except (User.DoesNotExist, UserProfile.DoesNotExist):
                self.fail(f"User {user.username} should exist in the database for testing batch user creation.")

        # test that the http response is correct.
        self.assertEqual(len(batch_response_model.created_users), len(self.batch_model.users))
        for created_user in batch_response_model.created_users:
            self.assertEqual(created_user.status, "success")
            self.assertEqual(created_user.account_number, self.batch_model.account_number)
            self.assertIsNone(created_user.error)

    def test_response_has_no_passwords(self):
        """Test that the response never sends back a password that the request gave."""
        passwords = [user.password for user in self.batch_model.users if user.password]
        self.assertTrue(passwords, "the fixture should give at least one user a password")
        response = self.client.post(self.url, data=json.dumps(self.batch_data), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        content = response.content.decode()
        for password in passwords:
            self.assertNotIn(password, content)
        for created_user in response.json()["created_users"]:
            self.assertNotIn("password", created_user)

    def test_failed_user_gets_a_fixed_error(self):
        """Test that a user who can't be created gets a fixed error, not the exception's text."""
        batch_data = self.batch_model.model_dump()
        batch_data["account_number"] = "0000-0000-0000"
        response = self.client.post(self.url, data=json.dumps(batch_data), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        for created_user in response.json()["created_users"]:
            self.assertEqual(created_user["status"], "failure")
            self.assertEqual(created_user["error"], "The user could not be created.")
            self.assertNotIn("password", created_user)

    def test_unexpected_failure_gets_a_fixed_error(self):
        """Test that a user whose creation fails unexpectedly gets the unknown error, and the batch still answers."""
        with patch(f"{BatchCreateUsersView.__module__}.run_create_user", side_effect=RuntimeError("internal detail")):
            response = self.client.post(self.url, data=json.dumps(self.batch_data), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertNotIn("internal detail", response.content.decode())
        created_users = response.json()["created_users"]
        self.assertEqual(len(created_users), len(self.batch_model.users))
        for created_user in created_users:
            self.assertEqual(created_user["status"], "failure")
            self.assertEqual(created_user["error"], "An unknown error occurred while creating the user.")

    def test_get_not_allowed(self):
        """Test GET method is not allowed."""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("GET method is not allowed", response.content.decode())

    def test_patch_not_allowed(self):
        """Test PATCH method is not allowed."""
        response = self.client.patch(self.url, data={"foo": "bar"}, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("PATCH method is not allowed", response.content.decode())

    def test_delete_not_allowed(self):
        """Test DELETE method is not allowed."""
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("DELETE method is not allowed", response.content.decode())

    def test_post_missing_body(self):
        """Test POST with missing body returns 400."""
        response = self.client.post(self.url, data=None, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("Request body is required", response.content.decode())

    def test_post_invalid_body(self):
        """Test POST with invalid body returns 400."""
        # Missing required fields
        invalid_data = {"foo": "bar"}
        logger.debug("calling self.client.post with data: %s", logging.SmarterFormattedText.json(invalid_data))
        response = self.client.post(self.url, data=invalid_data, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("Invalid request data", response.content.decode())

    def test_post_invalid_body_does_not_echo_input(self):
        """Test that a validation error names the field, but leaves out the values, which may be passwords."""
        user = self.batch_model.users[0].model_dump()
        user["email"] = "not-an-email"
        user["password"] = "a-password-that-must-not-leak"
        invalid_data = {"account_number": self.batch_model.account_number, "users": [user]}
        response = self.client.post(self.url, data=json.dumps(invalid_data), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        content = response.content.decode()
        self.assertIn("users.0.email", content)
        self.assertNotIn("a-password-that-must-not-leak", content)
        self.assertNotIn("not-an-email", content)

    def test_post_admin_user(self):
        """Test POST with is_admin True creates admin user."""
        admin_user = self.batch_model.users[0].model_copy()
        admin_user.is_admin = True
        batch_data = {"account_number": self.batch_model.account_number, "users": [admin_user.model_dump()]}
        logger.debug("calling self.client.post with data: %s", logging.SmarterFormattedText.json(batch_data))
        response = self.client.post(self.url, data=batch_data, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        resp_json = response.json()
        self.assertEqual(len(resp_json["created_users"]), 1)
        created = resp_json["created_users"][0]
        self.assertEqual(created["status"], "success")
        # Optionally, check is_staff or is_superuser if your model supports it
        user_obj = User.objects.get(username=admin_user.username)
        self.assertTrue(user_obj.is_staff or user_obj.is_superuser)
