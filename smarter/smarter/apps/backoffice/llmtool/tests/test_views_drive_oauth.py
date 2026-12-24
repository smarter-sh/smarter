"""Test :mod:`smarter.apps.backoffice.llmtool.views.drive_oauth`, the authorization of a cloud drive's plugin."""

from urllib.parse import parse_qs, urlparse

from django.test import Client

from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
from smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox import (
    DROPBOX_AUTHORIZATION_ENDPOINT,
    DROPBOX_TOKEN_ENDPOINT,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.oauth import (
    PENDING_AUTHORIZATIONS_SESSION_KEY,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.tests.base_classes import (
    DriveTestBase,
    json_response,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.urls import PluginReverseNames
from smarter.apps.backoffice.llmtool.views.drive_oauth import (
    authorize_url,
    callback_url,
)
from smarter.lib.django.shortcuts import reverse

TOKENS = {"access_token": "access-1", "token_type": "bearer", "expires_in": 14400, "refresh_token": "refresh-1"}


class TestDriveOAuthViews(DriveTestBase):
    """The plugin's Authorize url sends the user to the drive's provider, and the callback stores the tokens."""

    plugin: FileLibraryPlugin

    def setUp(self):
        super().setUp()
        self.plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_views_drive_oauth")
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)

    def authorize_path(self, plugin: FileLibraryPlugin) -> str:
        """The path of a plugin's Authorize url."""
        assert plugin.plugin_meta is not None
        return reverse(
            f"{PluginReverseNames.namespace}:{PluginReverseNames.drive_oauth_authorize}",
            kwargs={"hashed_id": plugin.plugin_meta.hashed_id},
        )

    def callback(self, **parameters: str):
        """Send the browser back to the callback, as the provider would."""
        path = reverse(f"{PluginReverseNames.namespace}:{PluginReverseNames.drive_oauth_callback}")
        response = self.client.get(path, parameters)
        return response

    def start(self) -> str:
        """Open the Authorize url, and return the state that the provider must send back."""
        response = self.client.get(self.authorize_path(self.plugin))
        self.assertEqual(response.status_code, 302)
        state = parse_qs(urlparse(response["Location"]).query)["state"][0]
        return state

    def test_the_whole_flow(self):
        """Authorize redirects to Dropbox; the callback stores the tokens and shows the plugin's manifest page."""
        response = self.client.get(self.authorize_path(self.plugin))
        location = response["Location"]
        self.assertTrue(location.startswith(f"{DROPBOX_AUTHORIZATION_ENDPOINT}?"))
        query = {key: values[0] for key, values in parse_qs(urlparse(location).query).items()}
        self.assertEqual(query["redirect_uri"], callback_url())
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response(TOKENS))
        response = self.callback(code="the-code", state=query["state"])
        self.assertEqual(response.status_code, 302)
        assert self.plugin.plugin_meta is not None
        self.assertIn(self.plugin.plugin_meta.hashed_id, response["Location"])
        self.assertTrue(response["Location"].endswith("?oauth=authorized"))
        plugin_data = PluginDataFileLibrary.objects.get(plugin_id=self.plugin.id)
        self.assertTrue(plugin_data.authorized)
        self.assertEqual(self.client.session[PENDING_AUTHORIZATIONS_SESSION_KEY], {})

    def test_a_state_is_used_once(self):
        """A callback whose state the user didn't start, or already used, fails."""
        state = self.start()
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response(TOKENS))
        self.callback(code="the-code", state=state)
        again = self.callback(code="the-code", state=state)
        self.assertTrue(again["Location"].endswith("?oauth=failed"))

    def test_a_refusal(self):
        """A user who denies at the provider is sent back to the plugin, which isn't authorized."""
        state = self.start()
        response = self.callback(error="access_denied", state=state)
        self.assertTrue(response["Location"].endswith("?oauth=failed"))
        self.assertEqual(self.http.sent_to(DROPBOX_TOKEN_ENDPOINT), [])

    def test_a_refused_code(self):
        """A code that the provider refuses sends the user back with failed."""
        state = self.start()
        self.http.route("POST", DROPBOX_TOKEN_ENDPOINT, json_response({"error": "invalid_grant"}, status=400))
        response = self.callback(code="the-code", state=state)
        self.assertTrue(response["Location"].endswith("?oauth=failed"))

    def test_a_drive_without_oauth(self):
        """A Google Drive plugin, which signs in with a service account, can't be authorized."""
        google = self.new_drive_plugin("google-drive-plugin.yaml", "test_views_drive_oauth_google")
        response = self.client.get(self.authorize_path(google))
        self.assertTrue(response["Location"].endswith("?oauth=failed"))

    def test_another_users_plugin(self):
        """A user who may not change the plugin can't authorize it, and an unknown plugin fails too."""
        self.client.force_login(self.non_admin_user)
        response = self.client.get(self.authorize_path(self.plugin))
        self.assertTrue(response["Location"].endswith("?oauth=failed"))
        self.assertEqual(self.http.requests, [])
        self.client.force_login(self.admin_user)
        unknown = reverse(
            f"{PluginReverseNames.namespace}:{PluginReverseNames.drive_oauth_authorize}",
            kwargs={"hashed_id": "not-a-hashed-id"},
        )
        response = self.client.get(unknown)
        self.assertTrue(response["Location"].endswith("?oauth=failed"))

    def test_urls(self):
        """The Authorize and redirect urls are absolute, on the platform's host."""
        assert self.plugin.plugin_meta is not None
        self.assertTrue(authorize_url(self.plugin.plugin_meta).endswith(self.authorize_path(self.plugin)))
        self.assertTrue(callback_url().startswith("http"))
        self.assertTrue(callback_url().endswith("/llm-tools/oauth/callback/"))
