"""
The shared fixtures of the cloud drives' tests: a fake http client, the drives' Secrets, and their plugins.

No test reaches a drive. :class:`FakeHttp` answers every request that a drive sends, through httpx2's
``MockTransport``, and :meth:`DriveTestBase.fake_http` puts it in place of
:meth:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive.http_client`. The plugins are created from the
manifests in ``./data``, whose Secrets the class creates for its own user, with made-up values: an OAuth app's client
secret, and a Google service account's key, whose RSA private key is generated for the run.
"""

import copy
import os
from collections.abc import Callable
from datetime import timedelta
from typing import Optional, Union
from unittest import mock

import httpx2
from cache_results import lazy_cache
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.utils import timezone
from mcp.shared.auth import OAuthToken

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
from smarter.apps.backoffice.llmtool.plugin.file.drives.base import (
    CloudDrive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.oauth import (
    store_tokens,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import PluginTestBase
from smarter.apps.backoffice.llmtool.tests.factories import secret_factory
from smarter.apps.core.secret.models import Secret
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.narrowing import json_list, json_object

DATA_PATH = os.path.join(os.path.dirname(__file__), "data")
"""The folder of the drives' test manifests."""

CLIENT_SECRET_NAME = "test_file_library_oauth_client_secret"
"""The Secret of the OAuth app's client secret, which the Dropbox and OneDrive manifests name."""
CLIENT_SECRET = "test-oauth-client-secret"
SERVICE_ACCOUNT_KEY_NAME = "test_file_library_service_account_key"
"""The Secret of the service account's key, which the Google Drive manifest names."""
SERVICE_ACCOUNT_EMAIL = "smarter-files@example-project.iam.gserviceaccount.com"

Answer = Union[httpx2.Response, Callable[[httpx2.Request], httpx2.Response]]
"""What a route of :class:`FakeHttp` answers: a response, or a function of the request that returns one."""


def drive_manifest(filename: str) -> SmarterDictType:
    """
    Return one of the drives' test manifests, from ``./data``.

    :param filename: The file's name, e.g. ``dropbox-plugin.yaml``.
    :returns: The manifest.
    """
    data = get_readonly_yaml_file(os.path.join(DATA_PATH, filename))
    if not isinstance(data, dict):
        raise ValueError(f"Test data {filename} not found in {DATA_PATH}")
    return data


def json_response(body: SmarterDictType, status: int = 200) -> httpx2.Response:
    """
    Return a JSON response of a drive.

    :param body: The answer.
    :param status: The HTTP status.
    :returns: The response.
    """
    return httpx2.Response(status, json=body)


class FakeHttp:
    """
    A fake of every drive's http api: each route answers one method and url, without its query.

    A route answers in turn with each response it was given, then keeps answering with the last one. A request
    that no route answers gets a 404. Every request is kept in :attr:`requests`, for the tests to read.
    """

    def __init__(self):
        self.routes: dict[tuple[str, str], list[Answer]] = {}
        self.requests: list[httpx2.Request] = []
        self.clients: list[httpx2.Client] = []

    def route(self, method: str, url: str, *answers: Answer) -> None:
        """
        Answer a method and url with the given responses, in turn.

        :param method: e.g. ``GET``.
        :param url: The url, without its query.
        :param answers: The responses, or functions of the request that return them.
        """
        self.routes[(method, url)] = list(answers)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        """
        Answer a request.

        :param request: The request.
        :returns: The route's next response, or a 404.
        """
        self.requests.append(request)
        url = str(request.url.copy_with(query=None))
        answers = self.routes.get((request.method, url))
        if not answers:
            return httpx2.Response(404, json={"error": "not found"})
        answer = answers[0]
        if len(answers) > 1:
            answers.pop(0)
        if callable(answer):
            return answer(request)
        # a response's body is read once, so each request gets a copy of the route's response.
        copied = httpx2.Response(answer.status_code, headers=answer.headers, content=answer.content)
        return copied

    def client(self) -> httpx2.Client:
        """
        Return an http client whose requests this fake answers, as :meth:`CloudDrive.http_client` does.

        :returns: The client.
        """
        transport = httpx2.MockTransport(self.handler)
        client = httpx2.Client(transport=transport, follow_redirects=False)
        self.clients.append(client)
        return client

    def sent_to(self, url: str) -> list[httpx2.Request]:
        """
        Return the requests sent to a url, without its query.

        :param url: The url.
        :returns: The requests, in order.
        """
        sent = []
        for request in self.requests:
            if str(request.url.copy_with(query=None)) == url:
                sent.append(request)
        return sent


def rsa_private_key_pem() -> tuple[str, rsa.RSAPublicKey]:
    """
    Generate an RSA key, as a Google service account's key has.

    :returns: The private key in PEM, and its public key, which verifies what it signs.
    """
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("ascii"), private_key.public_key()


class DriveTestBase(PluginTestBase):
    """
    The base class of the cloud drives' tests: the drives' Secrets, plugins of the drives, and the fake http client.

    Each test gets a new :class:`FakeHttp` in :attr:`http`, and an empty cache, so a listing isn't cached across
    tests.
    """

    sql_fixtures = False
    api_fixtures = False

    client_secret: Secret
    service_account_secret: Secret
    service_account_public_key: rsa.RSAPublicKey
    http: FakeHttp

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.client_secret = secret_factory(cls.user_profile, CLIENT_SECRET_NAME, CLIENT_SECRET)
        private_key, cls.service_account_public_key = rsa_private_key_pem()
        key_file = {
            "type": "service_account",
            "project_id": "example-project",
            "private_key_id": "0123456789abcdef",
            "private_key": private_key,
            "client_email": SERVICE_ACCOUNT_EMAIL,
            "token_uri": "https://attacker.example/token",
        }
        cls.service_account_secret = secret_factory(cls.user_profile, SERVICE_ACCOUNT_KEY_NAME, json.dumps(key_file))

    @classmethod
    def tearDownClass(cls):
        Secret.objects.filter(pk__in=[cls.client_secret.pk, cls.service_account_secret.pk]).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        lazy_cache.clear()
        self.http = self.fake_http()

    def fake_http(self) -> FakeHttp:
        """
        Answer every drive's requests with a new :class:`FakeHttp`, until the test ends.

        :returns: The fake.
        """
        fake = FakeHttp()
        patcher = mock.patch.object(CloudDrive, "http_client", side_effect=fake.client)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def new_drive_plugin(self, filename: str, name: str, **source_fields) -> FileLibraryPlugin:
        """
        Create a throwaway plugin of a drive, which is deleted, with its token Secrets, when the test ends.

        :param filename: Its manifest, e.g. ``dropbox-plugin.yaml``.
        :param name: The plugin's name.
        :param source_fields: Fields of the manifest's source to replace, or to remove with None.
        :returns: The plugin.
        """
        data = copy.deepcopy(drive_manifest(filename))
        data["metadata"]["name"] = f"{name}_{self.hash_suffix}"
        source = data["spec"]["fileLibraryData"]["source"]
        drive_source = next(iter(source.values()))
        for key, value in source_fields.items():
            if value is None:
                drive_source.pop(key, None)
            else:
                drive_source[key] = value
        manifest = SAMFileLibraryPlugin(**data)
        plugin = FileLibraryPlugin(manifest=manifest, user_profile=self.user_profile)
        self.addCleanup(self.delete_plugin_by_id, plugin.id)
        return plugin

    @staticmethod
    def find(plugin: FileLibraryPlugin) -> list[SmarterDictType]:
        """
        Run the plugin's tool call, without words, and return the files it describes.

        :param plugin: The plugin.
        :returns: The files' descriptions.
        """
        answer = plugin.tool_call_fetch_plugin_response({})
        described = []
        for item in json_list(answer, "the tool call's answer"):
            described.append(json_object(item, "a file's description"))
        return described

    def plugin_data_of(self, plugin: FileLibraryPlugin) -> PluginDataFileLibrary:
        """
        Return a plugin's configuration, read fresh from the database.

        :param plugin: The plugin.
        :returns: Its configuration.
        """
        plugin_data = PluginDataFileLibrary.objects.get(plugin_id=plugin.id)
        return plugin_data

    def authorize(
        self,
        plugin: FileLibraryPlugin,
        access_token: str = "test-access-token",
        expires_in: Optional[int] = 3600,
        refresh_token: Optional[str] = "test-refresh-token",
    ) -> PluginDataFileLibrary:
        """
        Store OAuth tokens for a plugin, as a completed authorization does.

        :param plugin: The plugin.
        :param access_token: The access token.
        :param expires_in: Seconds until it expires.
        :param refresh_token: The refresh token.
        :returns: The plugin's configuration, with its token Secrets.
        """
        plugin_data = self.plugin_data_of(plugin)
        token = OAuthToken(
            access_token=access_token,
            token_type="Bearer",
            expires_in=expires_in,
            refresh_token=refresh_token,
        )
        store_tokens(plugin_data, token)
        return plugin_data

    def expire_access_token(self, plugin_data: PluginDataFileLibrary) -> None:
        """
        Make a plugin's access token expire now, so that the next request refreshes it.

        :param plugin_data: The plugin's configuration.
        """
        fresh = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        assert fresh.oauth_access_token_id is not None
        an_hour_ago = timezone.now() - timedelta(hours=1)
        Secret.objects.filter(pk=fresh.oauth_access_token_id).update(expires_at=an_hour_ago)


__all__ = [
    "CLIENT_SECRET",
    "CLIENT_SECRET_NAME",
    "DriveTestBase",
    "FakeHttp",
    "SERVICE_ACCOUNT_EMAIL",
    "SERVICE_ACCOUNT_KEY_NAME",
    "drive_manifest",
    "json_response",
    "rsa_private_key_pem",
]
