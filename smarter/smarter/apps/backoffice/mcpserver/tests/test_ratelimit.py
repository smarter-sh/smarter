"""Tests for smarter.apps.backoffice.mcpserver.protocol.ratelimit, and the rate limits of the MCP server's views."""

from unittest import mock
from urllib.parse import urljoin

from django.test import Client, RequestFactory
from django.urls import reverse
from pydantic import JsonValue

from smarter.apps.backoffice.mcpserver.protocol import ratelimit
from smarter.apps.backoffice.mcpserver.services.acting_user import (
    ACTING_USER_HEADER,
    ActingUser,
    acting_user_headers,
    sign_acting_user,
)
from smarter.apps.backoffice.mcpserver.urls import MCPServerReverseNames
from smarter.apps.core.account.models import User
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.conf import smarter_settings
from smarter.lib import json

from .base_classes import MCPServerTestBase
from .operations_base import OperationsTestBase

SETTINGS_PATCH = "smarter.apps.backoffice.mcpserver.protocol.ratelimit.smarter_settings"

UNPATCHED_CURRENT_WINDOW = ratelimit.current_window
"""The real current_window, which every test of the module otherwise replaces with a window of its own."""

ACTING_USER_META = "HTTP_" + ACTING_USER_HEADER.upper().replace("-", "_")
"""The acting user header, as a keyword of Django's test client."""

PING: dict[str, JsonValue] = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

CHATTING_USER = User(pk=10**9 + 7, username="ratelimit_chatting_user")
"""An unsaved user, whom the platform signs requests for: only its id is signed."""


def tool_call(request_id: int) -> dict[str, JsonValue]:
    """Return a tools/call message of a tool that doesn't exist, which the server answers quickly."""
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": {"name": "no_such_tool"}}


class RateLimitMixin:
    """
    Gives each test small limits, a window of its own and a client address of its own.

    The window is fixed for the test, so that no count crosses a window's end in the middle of a
    test, and is unique to it, so that no test sees another's counts, including those of the
    shared unknown and platform buckets.
    """

    def setUp(self):
        super().setUp()  # type: ignore[misc]
        test_id = self.id()  # type: ignore[attr-defined]
        self.window = 10**8 + abs(hash(test_id)) % 10**6
        self.ip = f"9.{abs(hash(test_id)) % 250}.{len(test_id) % 250}.{abs(hash(test_id[::-1])) % 250}"
        window_patcher = mock.patch.object(ratelimit, "current_window", return_value=self.window)
        window_patcher.start()
        self.addCleanup(window_patcher.stop)  # type: ignore[attr-defined]
        settings_patcher = mock.patch(SETTINGS_PATCH)
        self.settings = settings_patcher.start()
        self.addCleanup(settings_patcher.stop)  # type: ignore[attr-defined]
        self.settings.app_mcpserver_rate_limit = 3
        self.settings.app_mcpserver_rate_limit_key = 4
        self.settings.app_mcpserver_rate_limit_unknown = 2
        self.settings.app_mcpserver_rate_limit_tool_calls = 2


class TestBuckets(RateLimitMixin, MCPServerTestBase):
    """Test the buckets: what each request counts against, and what a bucket keeps of its identity."""

    def test_address_bucket(self):
        """A request with a public address counts against it, and one without against the unknown addresses."""
        factory = RequestFactory()
        self.assertEqual(
            ratelimit.address_bucket(factory.post("/", HTTP_X_FORWARDED_FOR=self.ip)),
            ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip),
        )
        self.assertEqual(
            ratelimit.address_bucket(factory.post("/", REMOTE_ADDR="10.0.0.1")),
            ratelimit.Bucket(ratelimit.BucketKind.UNKNOWN),
        )

    def test_acting_user_bucket(self):
        """A signed request counts against its user, or the platform's one bucket for nobody."""
        self.assertEqual(
            ratelimit.acting_user_bucket(ActingUser(user_id=7)), ratelimit.Bucket(ratelimit.BucketKind.USER, "7")
        )
        self.assertEqual(
            ratelimit.acting_user_bucket(ActingUser(user_id=None)), ratelimit.Bucket(ratelimit.BucketKind.PLATFORM)
        )

    def test_limits(self):
        """An address has the per-address limit, the unknown addresses their own, and the rest the per-key limit."""
        self.assertEqual(ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip).request_limit(), 3)
        self.assertEqual(ratelimit.Bucket(ratelimit.BucketKind.UNKNOWN).request_limit(), 2)
        for kind in (ratelimit.BucketKind.KEY, ratelimit.BucketKind.USER, ratelimit.BucketKind.PLATFORM):
            self.assertEqual(ratelimit.Bucket(kind, "x").request_limit(), 4)
        self.assertEqual(ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip).tool_call_limit(), 2)

    def test_identity_is_never_kept(self):
        """Neither the cache key nor the repr holds the address or key, and the digest differs by kind."""
        bucket = ratelimit.key_bucket("a-very-secret-api-key")
        key = ratelimit.rate_limit_key("requests", bucket, self.window)
        self.assertNotIn("a-very-secret-api-key", key)
        self.assertNotIn("a-very-secret-api-key", repr(bucket))
        self.assertEqual(repr(bucket), "Bucket(key)")
        self.assertEqual(len(bucket.digest()), ratelimit.DIGEST_LENGTH)
        self.assertEqual(bucket.digest(), ratelimit.key_bucket("a-very-secret-api-key").digest())
        self.assertNotEqual(
            bucket.digest(), ratelimit.Bucket(ratelimit.BucketKind.USER, "a-very-secret-api-key").digest()
        )
        address = ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip)
        self.assertNotIn(self.ip, ratelimit.rate_limit_key("requests", address, self.window))

    def test_tool_calls_in(self):
        """Each tools/call message counts, in a batch too, and nothing else does."""
        self.assertEqual(ratelimit.TOOLS_CALL_METHOD, "tools/call")
        self.assertEqual(ratelimit.tool_calls_in(tool_call(1)), 1)
        self.assertEqual(ratelimit.tool_calls_in([tool_call(1), PING, tool_call(2), "junk"]), 2)
        self.assertEqual(ratelimit.tool_calls_in(PING), 0)
        self.assertEqual(ratelimit.tool_calls_in(None), 0)


class TestConsume(RateLimitMixin, MCPServerTestBase):
    """Test counting requests and tool calls against a bucket."""

    def test_request_limit(self):
        """A bucket may send its limit's number of requests in a window, and no more."""
        bucket = ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip)
        self.assertEqual([ratelimit.consume(bucket).is_over for _ in range(5)], [False, False, False, True, True])

    def test_buckets_are_separate(self):
        """One bucket's requests don't count against another's, even for the same identity."""
        address = ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip)
        for _ in range(3):
            ratelimit.consume(address)
        self.assertTrue(ratelimit.consume(address).is_over)
        self.assertFalse(ratelimit.consume(ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, "9.9.9.9")).is_over)
        self.assertFalse(ratelimit.consume(ratelimit.Bucket(ratelimit.BucketKind.USER, self.ip)).is_over)

    def test_tool_call_limit(self):
        """Tool calls have a limit of their own, which a batch's calls use up together."""
        bucket = ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip)
        first = ratelimit.consume(bucket, tool_calls=2)
        self.assertFalse(first.is_over)
        self.assertEqual(first.tool_calls.available, 0)
        refused = ratelimit.consume(bucket, tool_calls=1)
        self.assertTrue(refused.is_over)
        self.assertFalse(refused.requests.is_over)
        self.assertIn("too many tool calls", refused.refusal_message())
        listed = ratelimit.consume(bucket)
        self.assertFalse(listed.is_over)
        self.assertEqual(listed.tool_calls.count, 3)
        self.assertEqual(listed.tool_calls.available, 0)

    def test_disabled(self):
        """A limit of 0 turns its policy off: nothing is counted, and the headers leave it out."""
        self.settings.app_mcpserver_rate_limit = 0
        self.settings.app_mcpserver_rate_limit_tool_calls = 0
        bucket = ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip)
        states = [ratelimit.consume(bucket, tool_calls=5) for _ in range(10)]
        self.assertFalse(any(state.is_over for state in states))
        self.assertEqual(states[-1].headers(), {})

    def test_headers(self):
        """The headers list each policy's quota and window, and what is left of it."""
        bucket = ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip)
        with mock.patch.object(ratelimit, "retry_after", return_value=27):
            state = ratelimit.consume(bucket, tool_calls=1)
        headers = state.headers()
        self.assertEqual(
            headers[ratelimit.RATELIMIT_POLICY_HEADER],
            f'"requests";q=3;w={ratelimit.WINDOW_SECONDS}, "tool-calls";q=2;w={ratelimit.WINDOW_SECONDS}',
        )
        self.assertEqual(headers[ratelimit.RATELIMIT_HEADER], '"requests";a=2;w=27, "tool-calls";a=1;w=27')
        self.settings.app_mcpserver_rate_limit_tool_calls = 0
        with mock.patch.object(ratelimit, "retry_after", return_value=27):
            only_requests = ratelimit.consume(bucket).headers()
        self.assertEqual(only_requests[ratelimit.RATELIMIT_HEADER], '"requests";a=1;w=27')

    def test_expired_between_add_and_incr(self):
        """A count that expires between add() and incr() starts again."""
        with (
            mock.patch.object(ratelimit.lazy_cache, "add", return_value=False),
            mock.patch.object(ratelimit.lazy_cache, "incr", side_effect=ValueError("no such key")),
            mock.patch.object(ratelimit.lazy_cache, "set") as cache_set,
        ):
            self.assertEqual(ratelimit.increment("smarter.tests.ratelimit.expired", 2), 2)
        cache_set.assert_called_once()

    def test_retry_after(self):
        """Retry-After is the rest of the window, at least one second."""
        self.assertTrue(1 <= ratelimit.retry_after() <= ratelimit.WINDOW_SECONDS)
        with mock.patch.object(ratelimit.time, "time", return_value=ratelimit.WINDOW_SECONDS * 100 + 59.5):
            self.assertEqual(ratelimit.retry_after(), 1)

    def test_current_window(self):
        """Windows are numbered from the epoch."""
        with mock.patch.object(ratelimit.time, "time", return_value=ratelimit.WINDOW_SECONDS * 100 + 30):
            self.assertEqual(UNPATCHED_CURRENT_WINDOW(), 100)

    def test_client_ip(self):
        """The client's public address comes from the proxies' headers, and a private address is unknown."""
        factory = RequestFactory()
        self.assertEqual(ratelimit.client_ip(factory.post("/", HTTP_X_FORWARDED_FOR=f"{self.ip}, 10.0.0.1")), self.ip)
        self.assertEqual(ratelimit.client_ip(factory.post("/", REMOTE_ADDR=self.ip)), self.ip)
        self.assertIsNone(ratelimit.client_ip(factory.post("/", REMOTE_ADDR="10.0.0.1")))


class TestPublicEndpointRateLimit(RateLimitMixin, MCPServerTestBase):
    """Test the rate limits of the public endpoint's view."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.url = reverse(f"{MCPServerReverseNames.namespace}:{MCPServerReverseNames.public}")

    def post(self, body, **extra):
        return self.client.post(self.url, data=json.dumps(body), content_type="application/json", **extra)

    def test_limited(self):
        """A client over its limit is answered 429, with Retry-After, the RateLimit headers and a JSON-RPC error."""
        responses = [self.post(PING, HTTP_X_FORWARDED_FOR=self.ip) for _ in range(3)]
        self.assertEqual([response.status_code for response in responses], [200, 200, 200])
        self.assertEqual(
            [response[ratelimit.RATELIMIT_HEADER].split(";")[1] for response in responses], ["a=2", "a=1", "a=0"]
        )
        self.assertIn(ratelimit.RATELIMIT_POLICY_HEADER, responses[0])
        limited = self.post(PING, HTTP_X_FORWARDED_FOR=self.ip)
        self.assertEqual(limited.status_code, 429)
        self.assertTrue(1 <= int(limited["Retry-After"]) <= ratelimit.WINDOW_SECONDS)
        self.assertIn('"requests";a=0', limited[ratelimit.RATELIMIT_HEADER])
        self.assertEqual(limited.json()["error"]["code"], ratelimit.RATE_LIMITED)
        self.assertIsNone(limited.json()["id"])

    def test_unknown_addresses_share_a_bucket(self):
        """Requests whose address is unknown share one stricter bucket."""
        statuses = [self.post(PING, REMOTE_ADDR="10.0.0.1").status_code for _ in range(2)]
        self.assertEqual(statuses, [200, 200])
        self.assertEqual(self.post(PING, REMOTE_ADDR="10.0.0.2").status_code, 429)
        self.assertEqual(self.post(PING, HTTP_X_FORWARDED_FOR=self.ip).status_code, 200)

    def test_tool_calls(self):
        """A batch's tool calls count together, and a client over the tool call limit may still ping."""
        batch = self.post([tool_call(1), tool_call(2)], HTTP_X_FORWARDED_FOR=self.ip)
        self.assertEqual(batch.status_code, 200)
        self.assertIn('"tool-calls";a=0', batch[ratelimit.RATELIMIT_HEADER])
        refused = self.post(tool_call(3), HTTP_X_FORWARDED_FOR=self.ip)
        self.assertEqual(refused.status_code, 429)
        self.assertIn("too many tool calls", refused.json()["error"]["message"])
        self.assertEqual(self.post(PING, HTTP_X_FORWARDED_FOR=self.ip).status_code, 200)

    def test_not_json(self):
        """A body that is not JSON counts, and its 400 carries the headers."""
        response = self.client.post(self.url, data="{", content_type="application/json", HTTP_X_FORWARDED_FOR=self.ip)
        self.assertEqual(response.status_code, 400)
        self.assertIn(ratelimit.RATELIMIT_HEADER, response)

    def test_unknown_repository(self):
        """A repository that doesn't exist counts, and its 404 carries the headers."""
        url = reverse(
            f"{MCPServerReverseNames.namespace}:{MCPServerReverseNames.public_repository}",
            kwargs={"repository": "no-such-repository"},
        )
        response = self.client.post(
            url, data=json.dumps(PING), content_type="application/json", HTTP_X_FORWARDED_FOR=self.ip
        )
        self.assertEqual(response.status_code, 404)
        self.assertIn(ratelimit.RATELIMIT_HEADER, response)

    def test_signed_requests_count_against_their_user(self):
        """The platform's own requests count against the acting user, not the egress address they share."""
        for _ in range(3):
            self.post(PING, HTTP_X_FORWARDED_FOR=self.ip)
        self.assertEqual(self.post(PING, HTTP_X_FORWARDED_FOR=self.ip).status_code, 429)
        signed = sign_acting_user(CHATTING_USER)
        statuses = [
            self.post(PING, HTTP_X_FORWARDED_FOR=self.ip, **{ACTING_USER_META: signed}).status_code for _ in range(4)
        ]
        self.assertEqual(statuses, [200, 200, 200, 200])
        fifth = self.post(PING, HTTP_X_FORWARDED_FOR=self.ip, **{ACTING_USER_META: signed})
        self.assertEqual(fifth.status_code, 429)
        nobody = self.post(PING, HTTP_X_FORWARDED_FOR=self.ip, **{ACTING_USER_META: sign_acting_user(None)})
        self.assertEqual(nobody.status_code, 200)

    def test_forged_signature_counts_against_the_address(self):
        """A signature that this platform didn't make is ignored: the request counts against its address."""
        statuses = [
            self.post(PING, HTTP_X_FORWARDED_FOR=self.ip, **{ACTING_USER_META: "forged"}).status_code for _ in range(4)
        ]
        self.assertEqual(statuses, [200, 200, 200, 429])

    def test_platform_endpoints_get_the_signature(self):
        """The platform signs its requests to the public endpoint too, and to no other server."""
        public_url = urljoin(smarter_settings.environment_url, self.url)
        self.assertEqual(list(acting_user_headers(public_url, CHATTING_USER)), [ACTING_USER_HEADER])
        self.assertEqual(acting_user_headers("https://mcp.example.com/api/v1/mcp/smarter-project/", CHATTING_USER), {})


class TestStaffEndpointRateLimit(RateLimitMixin, OperationsTestBase):
    """Test the rate limits of the staff-only endpoint's view."""

    staff_token: SmarterAuthToken
    staff_key: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.staff_token, cls.staff_key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=cls.user_profile, name="test_ratelimit_staff", user=cls.admin_user, description="test"
        )

    @classmethod
    def tearDownClass(cls):
        SmarterAuthToken.objects.filter(pk=cls.staff_token.pk).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.url = reverse(f"{MCPServerReverseNames.namespace}:{MCPServerReverseNames.staff}")

    def post(self, body, key=None, **extra):
        if key is not None:
            extra["HTTP_AUTHORIZATION"] = f"Token {key}"
        return self.client.post(self.url, data=json.dumps(body), content_type="application/json", **extra)

    def test_api_key(self):
        """A valid key counts against itself, not its address, which other clients behind it keep."""
        statuses = [self.post(PING, key=self.staff_key, HTTP_X_FORWARDED_FOR=self.ip).status_code for _ in range(4)]
        self.assertEqual(statuses, [200, 200, 200, 200])
        limited = self.post(PING, key=self.staff_key, HTTP_X_FORWARDED_FOR=self.ip)
        self.assertEqual(limited.status_code, 429)
        self.assertIn(ratelimit.RATELIMIT_HEADER, limited)
        address_key = ratelimit.rate_limit_key(
            "requests", ratelimit.Bucket(ratelimit.BucketKind.ADDRESS, self.ip), self.window
        )
        self.assertEqual(ratelimit.current_count(address_key), 0)

    def test_no_credential_counts_against_the_address(self):
        """A request without a credential is 401 without the headers, and counts against its address."""
        refused = [self.post(PING, HTTP_X_FORWARDED_FOR=self.ip) for _ in range(4)]
        self.assertEqual([response.status_code for response in refused], [401, 401, 401, 429])
        self.assertNotIn(ratelimit.RATELIMIT_HEADER, refused[0])
        self.assertIn("Retry-After", refused[3])

    def test_forbidden_has_no_headers(self):
        """A signed user who isn't platform staff is 403, which tells them nothing about the limits."""
        response = self.post(PING, **{ACTING_USER_META: sign_acting_user(self.non_admin_user)})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(ratelimit.RATELIMIT_HEADER, response)

    def test_tool_calls(self):
        """A staff key's tool calls have their own limit too."""
        batch = self.post([tool_call(1), tool_call(2)], key=self.staff_key)
        self.assertEqual(batch.status_code, 200)
        refused = self.post(tool_call(3), key=self.staff_key)
        self.assertEqual(refused.status_code, 429)
        self.assertIn("too many tool calls", refused.json()["error"]["message"])
