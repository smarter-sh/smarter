"""
LinkedIn authentication backends for python-social-auth.

They are based on the backends described at https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html,
adapted to LinkedIn's current api.
"""

import datetime
from calendar import timegm
from datetime import timezone

from social_core.backends.oauth import BaseOAuth2
from social_core.backends.open_id_connect import OpenIdConnectAuth
from social_core.exceptions import AuthCanceled, AuthTokenError

from smarter.common.utils import mask_email
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class LinkedinOpenIdConnect(OpenIdConnectAuth):
    """
    LinkedIn OpenID Connect backend.

    LinkedIn deprecated its OAuth2 sign-in on August 1, 2023, in favor of OpenID Connect. See
    https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/sign-in-with-linkedin-v2.
    """

    name = "linkedin-openidconnect"
    """The identifier of the backend in urls and in the ``SOCIAL_AUTH_*`` settings."""

    OIDC_ENDPOINT = "https://www.linkedin.com/oauth"
    """The url at which LinkedIn publishes its OpenID Connect configuration, ``/.well-known/openid-configuration``."""

    TOKEN_ENDPOINT_AUTH_METHOD = "client_secret_post"
    """
    Sends the client's secret in the body of the token request.

    LinkedIn's configuration doesn't specify the method. Without this value, the base class would use HTTP basic
    authentication, which LinkedIn doesn't support.
    """

    def validate_claims(self, id_token: dict) -> None:
        """
        Validate the ``nbf`` (not before) and ``iat`` (issued at) claims of an id token.

        Unlike the base class, this method doesn't validate the nonce, because LinkedIn doesn't return one.

        :param id_token: The decoded id token.
        :raises AuthTokenError: If the token isn't valid yet, or was issued more than ``ID_TOKEN_MAX_AGE`` seconds ago.
        """
        utc_timestamp = timegm(datetime.datetime.now(timezone.utc).utctimetuple())

        if "nbf" in id_token and utc_timestamp < id_token["nbf"]:
            raise AuthTokenError(self, "Incorrect id_token: nbf")

        # Verify the token was issued in the last 10 minutes
        iat_leeway = self.setting("ID_TOKEN_MAX_AGE", self.ID_TOKEN_MAX_AGE)
        if utc_timestamp > id_token["iat"] + iat_leeway:
            raise AuthTokenError(self, "Incorrect id_token: iat")

        # Skip the nonce validation for linkedin as it does not provide any nonce.
        # https://stackoverflow.com/questions/76889585/issues-with-sign-in-with-linkedin-using-openid-connect


class LinkedinOAuth2(BaseOAuth2):
    """
    The backend for LinkedIn's OAuth2 api, which requests the scopes of OpenID Connect.

    LinkedIn has deprecated sign-in with its OAuth2 api. Prefer :class:`LinkedinOpenIdConnect`.
    """

    name = "linkedin-oauth2"
    """The identifier of the backend in urls and in the ``SOCIAL_AUTH_*`` settings."""

    AUTHORIZATION_URL = "https://www.linkedin.com/oauth/v2/authorization"
    """The page of LinkedIn on which the user signs in and grants access."""

    ACCESS_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
    """The endpoint that exchanges the authorization code for an access token."""

    USER_DETAILS_URL = "https://api.linkedin.com/v2/userinfo?projection=({projection})"
    """The endpoint that returns the profile of the user."""

    USER_EMAILS_URL = "https://api.linkedin.com/v2/emailAddress?q=members&projection=(elements*(handle~))"
    """The endpoint that returns the email address of the user."""

    ACCESS_TOKEN_METHOD = "POST"
    """The HTTP method of the request for an access token."""

    REDIRECT_STATE = False
    """Omits the state from the redirect url, because LinkedIn requires the url to match the registered one exactly."""

    DEFAULT_SCOPE = ["openid", "profile", "email"]
    """The permissions that the user is asked to grant."""

    EXTRA_DATA = [
        ("id", "id"),
        ("expires_in", "expires"),
        ("firstName", "first_name"),
        ("lastName", "last_name"),
        ("refresh_token", "refresh_token"),
        ("refresh_token_expires_in", "refresh_expires_in"),
    ]
    """The fields of LinkedIn's response that are stored with the user, and the names under which they are stored."""

    def _field_selectors(self) -> list:
        """
        Return the additional profile fields to request, from the ``FIELD_SELECTORS`` setting.

        :returns: The names of the fields, or an empty list if the setting is missing or None.
        """
        field_selectors = self.setting("FIELD_SELECTORS", [])
        # a FIELD_SELECTORS setting of None means no extra fields.
        if field_selectors is None:
            field_selectors = []
        return field_selectors

    def user_details_url(self) -> str:
        """
        Return the url of the user's profile.

        Its projection includes ``id``, ``firstName``, ``lastName`` and the fields of the ``FIELD_SELECTORS`` setting.

        :returns: The url.
        """
        extra_field_selectors = self._field_selectors()
        # use set() since LinkedIn fails when values are duplicated
        unique_field_selectors = set(["id", "firstName", "lastName"] + extra_field_selectors)
        fields_selectors = list(unique_field_selectors)
        # user sort to ease the tests URL mocking
        fields_selectors.sort()
        projection = ",".join(fields_selectors)
        url = self.USER_DETAILS_URL.format(projection=projection)
        return url

    def user_emails_url(self) -> str:
        """
        Return the url of the user's email addresses.

        :returns: The url.
        """
        return self.USER_EMAILS_URL

    def user_data(self, access_token, *args, **kwargs):
        """
        Fetch the user's profile.

        If the ``FIELD_SELECTORS`` setting includes ``emailAddress``, the user's first email address is added.

        :param access_token: The OAuth2 access token.
        :param args: Passed to :meth:`email_data`.
        :param kwargs: Passed to :meth:`email_data`.
        :returns: The profile.
        """
        response = self.get_json(self.user_details_url(), headers=self.user_data_headers(access_token))

        field_selectors = self._field_selectors()
        if "emailAddress" in set(field_selectors):
            emails = self.email_data(access_token, *args, **kwargs)
            if emails:
                response["emailAddress"] = emails[0]

        return response

    def email_data(self, access_token, *args, **kwargs):
        """
        Fetch the user's email addresses.

        :param access_token: The OAuth2 access token.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The email addresses.
        """
        response = self.get_json(self.user_emails_url(), headers=self.user_data_headers(access_token))
        email_addresses = []
        for element in response.get("elements", []):
            handle = element.get("handle~", {})
            email_address = handle.get("emailAddress")
            email_addresses.append(email_address)
        non_empty_email_addresses = list(filter(None, email_addresses))
        return non_empty_email_addresses

    def get_user_details(self, response: dict) -> dict:
        """
        Return the user details that python-social-auth requires, from a LinkedIn profile.

        The names default to ``unknown``, and the email address to ``unknown@mail.com``.

        :param response: The profile, from :meth:`user_data`.
        :returns: A dict with ``username``, ``fullname``, ``first_name``, ``last_name`` and ``email``.
        """

        def get_localized_name(name: dict) -> str:
            """
            Return a first or last name in its preferred locale.

            The name is an object such as:

            .. code-block:: python

                {
                    "localized": {"en_US": "Smith"},
                    "preferredLocale": {"country": "US", "language": "en"},
                }

            :param name: The name object.
            :returns: The name, or an empty string if there is none in the preferred locale.
            """
            preferred_locale = name["preferredLocale"]
            language = preferred_locale["language"]
            country = preferred_locale["country"]
            locale = f"{language}_{country}"
            localized_name = name["localized"].get(locale, "")
            return localized_name

        response_first_name = response.get("firstName")
        response_last_name = response.get("lastName")
        if response_first_name and response_last_name:
            fullname, first_name, last_name = self.get_user_names(
                first_name=get_localized_name(response["firstName"]),
                last_name=get_localized_name(response["lastName"]),
            )
        else:
            fullname, first_name, last_name = "unknown", "unknown", "unknown"

        email = response.get("emailAddress", "unknown@mail.com")
        retval = {
            "username": first_name + last_name,
            "fullname": fullname,
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
        }
        # The details are personal data (name, email), so only the username is logged.
        logger.debug("username=%s", mask_email(retval["username"]))
        return retval

    def user_data_headers(self, access_token: str) -> dict:
        """
        Return the headers of a request to LinkedIn's api.

        If the ``FORCE_PROFILE_LANGUAGE`` setting is a language, or True for the current language, it is sent as
        ``Accept-Language``.

        :param access_token: The OAuth2 access token.
        :returns: The headers.
        """
        headers = {}
        lang = self.setting("FORCE_PROFILE_LANGUAGE")
        if lang:
            if lang is True:
                lang = self.strategy.get_language()
            headers["Accept-Language"] = lang
        headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def request_access_token(self, *args, **kwargs):
        """
        Request an access token.

        LinkedIn requires the form data to be sent as query parameters.

        :param args: Passed to the base class.
        :param kwargs: Passed to the base class, with ``data`` renamed to ``params``.
        :returns: The response.
        """
        # LinkedIn expects a POST request with querystring parameters, despite
        # the spec http://tools.ietf.org/html/rfc6749#section-4.1.3
        kwargs["params"] = kwargs.pop("data")
        return super().request_access_token(*args, **kwargs)

    def process_error(self, data: dict) -> None:
        """
        Raise an exception if a response contains an OAuth2 error or a LinkedIn ``serviceErrorCode``.

        :param data: The response data.
        :raises AuthCanceled: If the response contains a ``serviceErrorCode``.
        """
        super().process_error(data)
        if data.get("serviceErrorCode"):
            reason = data.get("message")
            if not reason:
                reason = data.get("status")
            raise AuthCanceled(self, reason)


class LinkedinMobileOAuth2(LinkedinOAuth2):
    """LinkedIn OAuth2 backend for access tokens of LinkedIn's mobile SDK."""

    name = "linkedin-mobile-oauth2"

    def user_data_headers(self, access_token: str) -> dict:
        """
        Return the headers of a request to LinkedIn's api, including ``x-li-src: msdk``.

        :param access_token: The OAuth2 access token.
        :returns: The headers.
        """
        headers = super().user_data_headers(access_token)
        headers["x-li-src"] = "msdk"
        return headers
