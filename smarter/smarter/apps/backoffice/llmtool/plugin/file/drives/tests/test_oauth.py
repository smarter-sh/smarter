"""Test :mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`, the OAuth tokens of a cloud drive's plugin."""

import time
from urllib.parse import parse_qs, urlsplit

from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    SmarterCloudDriveOAuthError,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox import (
    DROPBOX_AUTHORIZATION_ENDPOINT,
    DROPBOX_TOKEN_ENDPOINT,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.oauth import (
    ACCESS_TOKEN_SECRET_SUFFIX,
    REFRESH_TOKEN_SECRET_SUFFIX,
    PendingDriveAuthorization,
    complete_authorization,
    current_access_token,
    endpoints_of,
    start_authorization,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.onedrive import (
    MICROSOFT_LOGIN,
)
from smarter.apps.core.secret.models import Secret

from .base_classes import CLIENT_SECRET, DriveTestBase, json_response

REDIRECT_URI = "https://platform.example.com/llm-tools/oauth/callback/"
ONEDRIVE_TOKEN_ENDPOINT = f"{MICROSOFT_LOGIN}/common/oauth2/v2.0/token"
TOKENS = {"access_token": "new-access-token", "token_type": "bearer", "expires_in": 14400, "refresh_token": "rt"}


class TestDriveOAuth(DriveTestBase):
    """A plugin's authorization starts with PKCE, stores its tokens in Secrets of its owner, and refreshes them."""

    @staticmethod
    def token_secret_ids(plugin_data: PluginDataFileLibrary) -> list[int]:
        """Return the ids of an authorized plugin's two token Secrets."""
        assert plugin_data.oauth_access_token_id is not None
        assert plugin_data.oauth_refresh_token_id is not None
        return [plugin_data.oauth_access_token_id, plugin_data.oauth_refresh_token_id]

    def test_start_authorization(self):
        """The authorization url asks for the drive's scopes, with PKCE, the state, and the drive's parameters."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_start")
        plugin_data = self.plugin_data_of(plugin)
        authorization_url, pending = start_authorization(plugin_data, REDIRECT_URI)
        parts = urlsplit(authorization_url)
        self.assertEqual(f"{parts.scheme}://{parts.netloc}{parts.path}", DROPBOX_AUTHORIZATION_ENDPOINT)
        query = parse_qs(parts.query)
        self.assertEqual(query["client_id"], ["test-dropbox-app-key"])
        self.assertEqual(query["redirect_uri"], [REDIRECT_URI])
        self.assertEqual(query["state"], [pending.state])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["token_access_type"], ["offline"])
        self.assertEqual(pending.plugin_id, plugin.id)
        self.assertNotIn(pending.code_verifier, authorization_url)

    def test_google_drive_has_no_authorization(self):
        """A drive that signs in with a service account has no OAuth endpoints."""
        plugin = self.new_drive_plugin("google-drive-plugin.yaml", "test_oauth_google")
        with self.assertRaises(SmarterCloudDriveOAuthError):
            endpoints_of(self.plugin_data_of(plugin))

    def test_complete_authorization(self):
        """The code is exchanged with the client secret and the verifier, and the tokens are stored in Secrets."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_complete")
        plugin_data = self.plugin_data_of(plugin)
        _, pending = start_authorization(plugin_data, REDIRECT_URI)
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response(TOKENS))
        complete_authorization(plugin_data, pending, "the-code")
        form = parse_qs(self.http.sent_to(DROPBOX_TOKEN_ENDPOINT)[0].read().decode())
        self.assertEqual(form["grant_type"], ["authorization_code"])
        self.assertEqual(form["code"], ["the-code"])
        self.assertEqual(form["code_verifier"], [pending.code_verifier])
        self.assertEqual(form["client_secret"], [CLIENT_SECRET])
        fresh = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        self.assertTrue(fresh.authorized)
        assert fresh.oauth_access_token is not None and fresh.oauth_refresh_token is not None
        self.assertEqual(fresh.oauth_access_token.get_secret(), "new-access-token")
        self.assertTrue(fresh.oauth_access_token.name.endswith(ACCESS_TOKEN_SECRET_SUFFIX))
        self.assertEqual(fresh.oauth_refresh_token.get_secret(), "rt")
        self.assertTrue(fresh.oauth_refresh_token.name.endswith(REFRESH_TOKEN_SECRET_SUFFIX))
        self.assertEqual(fresh.oauth_access_token.user_profile_id, self.user_profile.pk)
        self.assertEqual(current_access_token(fresh), "new-access-token")

    def test_complete_authorization_failures(self):
        """An expired authorization, a refused code, and a response without a refresh token all fail."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_failures")
        plugin_data = self.plugin_data_of(plugin)
        _, pending = start_authorization(plugin_data, REDIRECT_URI)
        expired = PendingDriveAuthorization(**{**pending.model_dump(), "expires_at": time.time() - 1})
        with self.assertRaises(SmarterCloudDriveOAuthError):
            complete_authorization(plugin_data, expired, "the-code")
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response({"error": "invalid_grant"}, status=400))
        with self.assertRaises(SmarterCloudDriveOAuthError):
            complete_authorization(plugin_data, pending, "the-code")
        without_refresh = {"access_token": "a", "token_type": "bearer", "expires_in": 14400}
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response(without_refresh))
        with self.assertRaises(SmarterCloudDriveOAuthError):
            complete_authorization(plugin_data, pending, "the-code")
        self.assertFalse(PluginDataFileLibrary.objects.get(pk=plugin_data.pk).authorized)

    def test_secret_name_taken(self):
        """A Secret of the name that Smarter needs, which it didn't create, stops the authorization."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_taken")
        plugin_data = self.plugin_data_of(plugin)
        taken = Secret(name=f"{plugin.name}{ACCESS_TOKEN_SECRET_SUFFIX}", user_profile=self.user_profile)
        taken.encrypted_value = Secret.encrypt("mine")
        taken.save()
        self.addCleanup(Secret.objects.filter(pk=taken.pk).delete)
        with self.assertRaises(SmarterCloudDriveOAuthError):
            self.authorize(plugin)
        self.assertFalse(PluginDataFileLibrary.objects.get(pk=plugin_data.pk).authorized)

    def test_refresh(self):
        """An expiring access token is refreshed with the refresh token, and Microsoft's refresh repeats the scopes."""
        plugin = self.new_drive_plugin("onedrive-plugin.yaml", "test_oauth_refresh")
        plugin_data = self.authorize(plugin, access_token="old-access-token")
        self.expire_access_token(plugin_data)
        self.http.route("POST", ONEDRIVE_TOKEN_ENDPOINT, json_response(TOKENS))
        self.assertEqual(current_access_token(plugin_data), "new-access-token")
        form = parse_qs(self.http.sent_to(ONEDRIVE_TOKEN_ENDPOINT)[0].read().decode())
        self.assertEqual(form["grant_type"], ["refresh_token"])
        self.assertEqual(form["refresh_token"], ["test-refresh-token"])
        self.assertIn("offline_access", form["scope"][0])
        # the new token is stored, so the next request uses it without a refresh.
        self.assertEqual(current_access_token(plugin_data), "new-access-token")
        self.assertEqual(len(self.http.sent_to(ONEDRIVE_TOKEN_ENDPOINT)), 1)

    def test_refresh_keeps_the_refresh_token(self):
        """A refresh that returns no refresh token, as Dropbox's does, keeps the one the plugin has."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_keep_refresh")
        plugin_data = self.authorize(plugin)
        self.expire_access_token(plugin_data)
        refreshed = {"access_token": "dropbox-new", "token_type": "bearer", "expires_in": 14400}
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response(refreshed))
        self.assertEqual(current_access_token(plugin_data), "dropbox-new")
        fresh = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        assert fresh.oauth_refresh_token is not None
        self.assertEqual(fresh.oauth_refresh_token.get_secret(), "test-refresh-token")
        form = parse_qs(self.http.sent_to(DROPBOX_TOKEN_ENDPOINT)[0].read().decode())
        self.assertNotIn("scope", form)

    def test_refused_refresh(self):
        """A refused refresh says to authorize the plugin again."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_refused")
        plugin_data = self.authorize(plugin)
        self.expire_access_token(plugin_data)
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response({"error": "invalid_grant"}, status=400))
        with self.assertRaises(SmarterCloudDriveOAuthError) as raised:
            current_access_token(plugin_data)
        self.assertIn("authorized again", str(raised.exception))

    def test_lost_refresh_token(self):
        """A refresh token that can't be read says to authorize the plugin again."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_lost")
        plugin_data = self.authorize(plugin)
        self.expire_access_token(plugin_data)
        fresh = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        assert fresh.oauth_refresh_token_id is not None
        # bytes that Fernet can't decrypt, e.g. after the platform's encryption key changed.
        Secret.objects.filter(pk=fresh.oauth_refresh_token_id).update(encrypted_value=b"not encrypted")
        with self.assertRaises(SmarterCloudDriveOAuthError):
            current_access_token(plugin_data)

    def test_not_authorized(self):
        """A plugin that no one authorized has no access token."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_none")
        with self.assertRaises(SmarterCloudDriveOAuthError):
            current_access_token(self.plugin_data_of(plugin))

    def test_a_new_oauth_app_forgets_the_tokens(self):
        """Changing the OAuth app, or the source, deletes the tokens, which were issued to the old app."""
        plugin = self.new_drive_plugin("onedrive-plugin.yaml", "test_oauth_new_app")
        plugin_data = self.authorize(plugin)
        fresh = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        token_ids = self.token_secret_ids(fresh)
        fresh.folder = "/Elsewhere"
        fresh.save()
        self.assertTrue(PluginDataFileLibrary.objects.get(pk=plugin_data.pk).authorized)
        fresh.tenant = "organizations"
        fresh.save()
        self.assertFalse(PluginDataFileLibrary.objects.get(pk=plugin_data.pk).authorized)
        self.assertFalse(Secret.objects.filter(pk__in=token_ids).exists())

    def test_deleting_the_plugin_deletes_its_tokens(self):
        """The token Secrets go with the plugin; the client secret's Secret stays."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_delete")
        plugin_data = self.authorize(plugin)
        fresh = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        token_ids = self.token_secret_ids(fresh)
        self.delete_plugin_by_id(plugin.id)
        self.assertFalse(Secret.objects.filter(pk__in=token_ids).exists())
        self.assertTrue(Secret.objects.filter(pk=self.client_secret.pk).exists())

    def test_store_tokens_updates_its_secrets(self):
        """Storing tokens again writes the same Secrets."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_oauth_store")
        plugin_data = self.authorize(plugin)
        first = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        self.authorize(plugin, access_token="second")
        second = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        self.assertEqual(first.oauth_access_token_id, second.oauth_access_token_id)
        self.assertEqual(current_access_token(second), "second")
