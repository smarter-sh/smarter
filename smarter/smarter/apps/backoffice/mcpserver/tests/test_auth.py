"""Tests for smarter.apps.backoffice.mcpserver.protocol.auth: the credentials of a request, and the platform's staff."""

from http import HTTPStatus
from typing import Optional
from unittest import mock

from django.test import RequestFactory
from rest_framework.exceptions import AuthenticationFailed

from smarter.apps.backoffice.mcpserver.protocol.auth import (
    acting_staff_user,
    api_key,
    bearer_token,
    operations_address_allowed,
    staff_user,
)
from smarter.apps.backoffice.mcpserver.services.acting_user import sign_acting_user
from smarter.apps.core.platform.api.token_authentication import SmarterAddressRefused
from smarter.common.conf.settings import Settings
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import TOKEN


class TestAuth(SmarterTestBase):
    """Test the reading of a request's credentials."""

    def test_bearer_token(self):
        """The token of an Authorization: Bearer header is read, and nothing else."""
        factory = RequestFactory()
        cases: list[tuple[SmarterDictType, Optional[str]]] = [
            ({}, None),
            ({"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}, TOKEN),
            ({"HTTP_AUTHORIZATION": f"  bearer   {TOKEN}  "}, TOKEN),
            ({"HTTP_AUTHORIZATION": "Bearer "}, None),
            ({"HTTP_AUTHORIZATION": f"Token {TOKEN}"}, None),
            ({"HTTP_AUTHORIZATION": f"Basic {TOKEN}"}, None),
        ]
        for headers, expected in cases:
            with self.subTest(headers=headers):
                token = bearer_token(factory.post("/", **headers))
                self.assertEqual(token.get_secret_value() if token else None, expected)
                if token:
                    self.assertNotIn(TOKEN, repr(token))

    def test_api_key(self):
        """The key of an Authorization: Token header is read, and nothing else."""
        factory = RequestFactory()
        cases: list[tuple[SmarterDictType, Optional[str]]] = [
            ({}, None),
            ({"HTTP_AUTHORIZATION": "Token abc123"}, "abc123"),
            ({"HTTP_AUTHORIZATION": "  token   abc123  "}, "abc123"),
            ({"HTTP_AUTHORIZATION": "Token "}, None),
            ({"HTTP_AUTHORIZATION": "Bearer abc123"}, None),
        ]
        for headers, expected in cases:
            with self.subTest(headers=headers):
                self.assertEqual(api_key(factory.post("/", **headers)), expected)

    def test_staff_key_refused_at_its_address(self):
        """A key refused at its address is 403, any other failure 401; the request's address is passed on."""
        request = RequestFactory().post("/", HTTP_AUTHORIZATION="Token abc123", REMOTE_ADDR="10.8.0.3")
        authenticate = (
            "smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication.authenticate_credentials"
        )
        with mock.patch(authenticate, side_effect=SmarterAddressRefused()):
            self.assertEqual(staff_user(request), (None, HTTPStatus.FORBIDDEN))
        with mock.patch(authenticate, side_effect=AuthenticationFailed()):
            self.assertEqual(staff_user(request), (None, HTTPStatus.UNAUTHORIZED))
        with mock.patch("smarter.apps.backoffice.mcpserver.protocol.auth.SmarterTokenAuthentication") as authentication:
            authentication.return_value.authenticate_credentials.side_effect = AuthenticationFailed()
            staff_user(request)
        authentication.assert_called_once_with(client_address="10.8.0.3")

    def test_operations_address_allowed(self):
        """Without networks, every address; with them, only theirs, read from what the proxies wrote."""
        factory = RequestFactory()
        inside = factory.post("/", REMOTE_ADDR="10.8.0.3")
        outside = factory.post("/", REMOTE_ADDR="10.9.0.3")
        forged = factory.post("/", REMOTE_ADDR="10.9.0.3", HTTP_X_REAL_IP="10.8.0.3")
        self.assertTrue(operations_address_allowed(outside))
        with mock.patch.object(
            Settings,
            "app_mcpserver_operations_allowed_cidrs",
            new_callable=mock.PropertyMock,
            return_value=["10.8.0.0/16"],
            create=True,
        ):
            self.assertTrue(operations_address_allowed(inside))
            self.assertFalse(operations_address_allowed(outside))
            self.assertFalse(operations_address_allowed(forged))

    def test_staff_user_without_a_key(self):
        """A request without an api key is unauthorized."""
        request = RequestFactory().post("/")
        self.assertEqual(staff_user(request), (None, HTTPStatus.UNAUTHORIZED))

    def test_acting_staff_user(self):
        """A value that this platform did not sign is unauthorized, and one signed for nobody may list the tools."""
        self.assertEqual(acting_staff_user("not signed"), (None, HTTPStatus.UNAUTHORIZED))
        self.assertEqual(acting_staff_user(sign_acting_user(None)), (None, HTTPStatus.OK))
