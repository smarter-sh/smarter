# pylint: disable=protected-access
"""Test Api v1 CLI base class for brokered commands."""

from http import HTTPStatus
from unittest.mock import patch
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import OperationalError
from django.middleware.csrf import CSRF_SECRET_LENGTH
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError
from rest_framework.test import APIClient

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.backoffice.api.v1.cli.views.base import (
    BUG_REPORT,
    APIV1CLIViewBadRequestError,
    APIV1CLIViewError,
    CliBaseApiView,
    bug_report_note,
    client_error_in,
    describe_exception,
    format_validation_error,
    http_status_for_exception,
)
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerInternalError,
    SAMBrokerNotFoundError,
    SAMBrokerPermissionError,
)
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_class import ApiV1CliTestBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])


class TestApiCliV1BaseClass(ApiV1CliTestBase):
    """
    Test Api v1 CLI coverage gaps in base class for brokered commands.

    41, 85-89, 115, 138, 165, 178, 197-198, 211, 249-252, 260-262, 274, 294-295, 301-305, 326-360

    This class is a subclass of ApiV1TestBase, which gives us access to the
    setUpClass and tearDownClass methods, which are used to uniformly
    create and delete a user, account, user_profile and token record for
    testing purposes. ApiV1CliTestBase gives us access to the abstract methods
    that we need to implement in order to test the Api v1 CLI commands for
    User.
    """

    def setUp(self):
        super().setUp()
        self.kwargs = {SAMKeys.KIND.value: SAMKinds.ACCOUNT.value}
        self.query_params = urlencode({"username": self.non_admin_user.username})
        self.public_path = reverse(self.namespace + ApiV1CliReverseViews.example_manifest, kwargs=self.kwargs)
        self.private_path = reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)

    def authentication_scenarios(
        self, path, wrong_key: bool = False, missing_key: bool = False, session_authentication: bool = False
    ) -> tuple[SmarterDictType, int]:
        """Prepare and get a response from an api/v1/ endpoint."""
        logger.info(
            "testing API endpoint: %s, wrong_key: %s, missing_key: %s, session_authentication: %s",
            path,
            wrong_key,
            missing_key,
            session_authentication,
        )
        client = APIClient()
        headers_wrong_key = {"HTTP_AUTHORIZATION": "Token WRONG_KEY"}
        headers_missing_key: dict[str, str] = {}

        response = None
        if wrong_key:
            response = client.post(path=path, data=None, content_type="application/json", headers=headers_wrong_key)
        elif missing_key:
            response = client.post(path=path, data=None, content_type="application/json", headers=headers_missing_key)
        elif session_authentication:
            client.force_login(user=self.non_admin_user)
            response = client.post(path=path, data=None, content_type="application/json")

        if response is None:
            raise ValueError("No response was generated.")

        response_content = response.content.decode("utf-8")
        response_json = json.loads(response_content)
        logger.info("Response from %s: Status Code: %s,\n%s", path, response.status_code, response_json)
        return response_json, response.status_code

    def test_baseauthentication_with_apikey(self):
        """Control test to ensure that the actual expected cases really works."""
        response, status = self.get_response(path=self.public_path)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())

    def test_bad_authentication_public_url(self):
        """Verify that wrong key authentication is insufficient to access the endpoint."""
        _, status = self.authentication_scenarios(path=self.public_path, wrong_key=True)
        self.assertEqual(status, HTTPStatus.OK)

    def test_authentication_with_no_apikey_public(self):
        """Verify that missing key authentication is insufficient to access the endpoint."""
        response, status = self.authentication_scenarios(path=self.public_path, missing_key=True)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())

    def test_authentication_with_no_apikey_private(self):
        """Verify that missing key authentication is insufficient to access the endpoint."""
        response, status = self.authentication_scenarios(path=self.private_path, missing_key=True)
        self.assertEqual(status, HTTPStatus.FORBIDDEN)
        self.assertIn(SmarterJournalApiResponseKeys.ERROR, response.keys())

    def test_authentication_without_a_key_logs_a_warning(self):
        """A request without a key is the client's error: a WARNING with no instructions, and the 403 says how (#972)."""
        # the view logs why authentication failed; the api_request_failed receiver logs the failed request.
        with (
            patch("smarter.apps.backoffice.api.v1.cli.views.base.logger") as mock_logger,
            patch("smarter.apps.backoffice.api.receivers.logger") as receiver_logger,
        ):
            response, status = self.authentication_scenarios(path=self.private_path, missing_key=True)
        self.assertEqual(status, HTTPStatus.FORBIDDEN)
        self.assertIn("Authorization: Token", json.dumps(response))
        mock_logger.error.assert_not_called()
        receiver_logger.error.assert_not_called()
        receiver_logger.warning.assert_called_once()
        logged = str(mock_logger.warning.call_args_list) + str(receiver_logger.warning.call_args_list)
        self.assertIn("no Authorization header", logged)
        self.assertNotIn(smarter_settings.platform_branding_support_email, logged)
        self.assertNotIn("Token ", logged)

    def test_authentication_with_a_wrong_key_logs_a_warning(self):
        """A request with a wrong key is the client's error: a WARNING, not an ERROR (#972)."""
        with (
            patch("smarter.apps.backoffice.api.v1.cli.views.base.logger") as mock_logger,
            patch("smarter.apps.backoffice.api.receivers.logger") as receiver_logger,
        ):
            _, status = self.authentication_scenarios(path=self.private_path, wrong_key=True)
        self.assertEqual(status, HTTPStatus.FORBIDDEN)
        mock_logger.error.assert_not_called()
        receiver_logger.error.assert_not_called()

    def test_authentication_with_session(self):
        """Verify that session authentication also works api requests."""
        _, status = self.authentication_scenarios(path=self.public_path, session_authentication=True)
        self.assertEqual(status, HTTPStatus.OK)

    def csrf_failure(self, cookie: str | None, header: str | None) -> tuple[int, str]:
        """POST to a private url from a signed-in session that enforces CSRF, and return the status and error."""
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user=self.non_admin_user)
        if cookie is not None:
            client.cookies[settings.CSRF_COOKIE_NAME] = cookie
        headers = {"X-CSRFToken": header} if header is not None else {}
        response = client.post(path=self.private_path, data=None, content_type="application/json", headers=headers)
        return response.status_code, json.dumps(json.loads(response.content))

    def test_a_session_without_a_csrf_cookie_is_told_so(self):
        """A signed-in session whose csrftoken cookie expired gets a 403 that says so, not "Authorization header is missing" (issue #885)."""
        status, error = self.csrf_failure(cookie=None, header=None)
        self.assertEqual(status, HTTPStatus.FORBIDDEN)
        self.assertIn("CSRF cookie not set.", error)
        self.assertNotIn("Authorization", error)

    def test_a_session_with_a_wrong_csrf_token_is_told_so(self):
        """A signed-in session whose X-CSRFToken doesn't match its cookie gets a 403 that says so."""
        status, error = self.csrf_failure(cookie="a" * CSRF_SECRET_LENGTH, header="b" * CSRF_SECRET_LENGTH)
        self.assertEqual(status, HTTPStatus.FORBIDDEN)
        self.assertIn("CSRF token missing or incorrect.", error)

    def test_a_session_with_its_csrf_token_succeeds(self):
        """Control: a signed-in session that sends its cookie's token gets past the CSRF check.

        The private url describes an Account, which a user who isn't a superuser may not, so the
        request still fails, with a 403 of its own: what matters is that it isn't a CSRF failure.
        """
        _, error = self.csrf_failure(cookie="a" * CSRF_SECRET_LENGTH, header="a" * CSRF_SECRET_LENGTH)
        self.assertNotIn("CSRF", error)
        self.assertIn("SAMBrokerPermissionError", error)


class Temperature(BaseModel):
    """A model whose validation error the tests below format."""

    defaultTemperature: float = Field(..., ge=0.0, le=1.0)


def pydantic_validation_error(**data) -> PydanticValidationError:
    try:
        Temperature(**data)
    except PydanticValidationError as e:
        return e
    raise AssertionError("expected a validation error")


class SAMTestBrokerError(SAMBrokerError):
    """A broker's own error class, like SAMLLMClientBrokerError."""


def raised_from(error: BaseException, cause: BaseException) -> BaseException:
    try:
        raise error from cause
    except BaseException as e:  # pylint: disable=broad-except
        return e


class TestCliExceptionClassification(SmarterTestBase):
    """Test the HTTP status and the description of the error response for each kind of exception."""

    def test_status(self):
        cases = [
            (pydantic_validation_error(defaultTemperature=2), HTTPStatus.BAD_REQUEST),
            (DjangoValidationError({"provider": ["not a valid provider"]}), HTTPStatus.BAD_REQUEST),
            (SAMValidationError("A manifest must be a YAML object"), HTTPStatus.BAD_REQUEST),
            (APIV1CLIViewBadRequestError("unknown kind"), HTTPStatus.BAD_REQUEST),
            # a broker's own error class, which is a subclass of SAMBrokerError
            (SAMTestBrokerError("invalid"), HTTPStatus.BAD_REQUEST),
            (raised_from(SAMTestBrokerError("failed"), DjangoValidationError("bad")), HTTPStatus.BAD_REQUEST),
            # a broker error that a database error caused is not the client's error
            (raised_from(SAMTestBrokerError("failed"), OperationalError("gone")), HTTPStatus.INTERNAL_SERVER_ERROR),
            (SAMBrokerNotFoundError("missing"), HTTPStatus.NOT_FOUND),
            (SAMBrokerPermissionError("admins only"), HTTPStatus.FORBIDDEN),
            (SAMBrokerInternalError("bug"), HTTPStatus.INTERNAL_SERVER_ERROR),
            (APIV1CLIViewError("bug"), HTTPStatus.INTERNAL_SERVER_ERROR),
            (RuntimeError("bug"), HTTPStatus.INTERNAL_SERVER_ERROR),
        ]
        for e, status in cases:
            with self.subTest(e=repr(e)):
                self.assertEqual(http_status_for_exception(e), status)

    def test_client_error_in(self):
        cause = DjangoValidationError("bad")
        self.assertIs(client_error_in(raised_from(SAMTestBrokerError("failed"), cause)), cause)
        self.assertIsNone(client_error_in(raised_from(SAMTestBrokerError("failed"), OperationalError("gone"))))

    def test_format_validation_error(self):
        description = format_validation_error(pydantic_validation_error(defaultTemperature=2.5))
        self.assertIn("Temperature is not valid", description)
        self.assertIn("defaultTemperature: Input should be less than or equal to 1 (got 2.5)", description)
        long_input = format_validation_error(pydantic_validation_error(defaultTemperature="x" * 500))
        self.assertLess(len(long_input), 300)
        self.assertEqual(
            format_validation_error(DjangoValidationError({"app_info_url": ["Enter a valid URL."]})),
            "app_info_url: Enter a valid URL.",
        )
        self.assertEqual(format_validation_error(DjangoValidationError(["first", "second"])), "first second")
        self.assertEqual(format_validation_error(ValueError("plain")), "plain")

    def test_describe_exception(self):
        """Test that a client error says what is wrong, and that only a 500 asks for a bug report."""
        e: BaseException = pydantic_validation_error(defaultTemperature=-1)
        description = describe_exception(e, http_status_for_exception(e))
        assert description is not None
        self.assertIn("defaultTemperature", description)
        self.assertNotIn(BUG_REPORT, description)

        e = raised_from(SAMTestBrokerError("Failed to apply"), DjangoValidationError({"app_name": ["too long"]}))
        description = describe_exception(e, http_status_for_exception(e))
        assert description is not None
        self.assertIn("Failed to apply", description)
        self.assertIn("app_name: too long", description)
        self.assertNotIn(BUG_REPORT, description)

        # a 500's description names the exception; its bug report note is for the client only
        e = RuntimeError("unexpected")
        description = describe_exception(e, http_status_for_exception(e))
        assert description is not None
        self.assertNotIn(BUG_REPORT, description)
        self.assertIn("RuntimeError", description)
        self.assertIn("unexpected", description)

        # other errors, e.g. not found, keep their own message
        self.assertIsNone(describe_exception(SAMBrokerNotFoundError("missing"), HTTPStatus.NOT_FOUND))

    def test_bug_report_note(self):
        """Test that only a 500 asks the client for a bug report."""
        self.assertEqual(bug_report_note(HTTPStatus.INTERNAL_SERVER_ERROR.value), BUG_REPORT)
        self.assertIsNone(bug_report_note(HTTPStatus.BAD_REQUEST.value))
        self.assertIsNone(bug_report_note(HTTPStatus.NOT_FOUND.value))


class TestCliBaseApiViewMembers(SmarterTestBase):
    """Test CliBaseApiView members that the cli endpoints don't reach."""

    def test_options_needs_no_permissions(self):
        """A CORS preflight OPTIONS request is not authenticated."""
        view = CliBaseApiView()
        view.request = type("Request", (), {"method": "OPTIONS"})()
        self.assertEqual(view.get_permissions(), [])

    def test_manifest_data_from_a_string(self):
        view = CliBaseApiView()
        view._manifest_data = '{"kind": "Plugin"}'
        self.assertEqual(view.manifest_data, {"kind": "Plugin"})

    def test_ready_state(self):
        view = CliBaseApiView()
        self.assertEqual(view.is_cli_base_api_view_ready_state, view.formatted_state_ready)
