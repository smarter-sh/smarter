"""Test :mod:`smarter.apps.frontoffice.llmclient.end_users`, the users of the applications that embed an LLMClient's chat."""

import json
import secrets
import time
from http import HTTPStatus
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import RequestFactory
from jwt.algorithms import RSAAlgorithm

from smarter.apps.backoffice.llmtool.plugin.safe_http import SafeHttpError, SafeResponse
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.apps.frontoffice.llmclient import end_users
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType

MODULE = "smarter.apps.frontoffice.llmclient.end_users"
USER_ID = "user-1234"
AUDIENCE = "my-application"
KEY_ID = "key-1"


class EndUserTestCase(TestAccountMixin):
    """An LLMClient whose users' tokens are signed with a Secret."""

    signing_secret: str
    secret: Secret
    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.signing_secret = secrets.token_hex(32)
        cls.secret = secret_factory(
            user_profile=cls.user_profile,
            name=f"test_end_users_{cls.hash_suffix}",
            description="For unit testing.",
            value=cls.signing_secret,
        )
        cls.llmclient = LLMClient.objects.create(
            name=f"test_end_users_{cls.hash_suffix}", user_profile=cls.user_profile
        )

    @classmethod
    def tearDownClass(cls):
        try:
            LLMClient.objects.filter(pk=cls.llmclient.pk).delete()
            Secret.objects.filter(pk=cls.secret.pk).delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.configure(authentication_mode="optional", authentication_secret=self.secret)

    def configure(self, **fields):
        """Set the LLMClient's authentication, and clear the rest of it."""
        values = {
            "authentication_mode": "optional",
            "authentication_secret": None,
            "authentication_issuer": "",
            "authentication_audience": "",
        }
        values.update(fields)
        for name, value in values.items():
            setattr(self.llmclient, name, value)

    def claims(self, **changes) -> SmarterDictType:
        """A token's claims.

        A change to None removes the claim.
        """
        claims: SmarterDictType = {"sub": USER_ID, "exp": int(time.time()) + 300}
        claims.update(changes)
        return {name: value for name, value in claims.items() if value is not None}

    def token(self, key=None, algorithm: str = "HS256", headers=None, **changes) -> str:
        return jwt.encode(self.claims(**changes), key or self.signing_secret, algorithm=algorithm, headers=headers)

    def assert_refused(self, token: str, log_level: str = "warning"):
        """The token is refused, and neither it nor its user is in the log."""
        with patch(f"{MODULE}.tokens.logger") as logger:
            with self.assertRaises(end_users.PromptChatApiUnauthorizedError) as context:
                end_users.verify_end_user_token(self.llmclient, token)
        self.assertEqual(context.exception.status, HTTPStatus.UNAUTHORIZED)
        getattr(logger, log_level).assert_called_once()
        logged = str(logger.mock_calls)
        self.assertNotIn(token, logged)
        self.assertNotIn(USER_ID, logged)


class TestEndUserKey(EndUserTestCase):
    """Test the hash that stands for a user."""

    def test_the_key_is_stable_and_does_not_hold_the_id(self):
        key = end_users.end_user_key(1, USER_ID)
        self.assertEqual(key, end_users.end_user_key(1, USER_ID))
        self.assertRegex(key, r"^[0-9a-f]{64}$")

    def test_the_key_differs_by_user_and_by_llmclient(self):
        self.assertNotEqual(end_users.end_user_key(1, USER_ID), end_users.end_user_key(1, "somebody-else"))
        self.assertNotEqual(end_users.end_user_key(1, USER_ID), end_users.end_user_key(2, USER_ID))


class TestSecretTokens(EndUserTestCase):
    """Test tokens that the application signs with a shared secret."""

    def test_a_valid_token(self):
        # names, email addresses and other claims are ignored.
        end_user = end_users.verify_end_user_token(self.llmclient, self.token(email="ada@example.com"))
        self.assertEqual(end_user.user_id, USER_ID)
        self.assertEqual(end_user.key, end_users.end_user_key(self.llmclient.pk, USER_ID))
        self.assertNotIn(USER_ID, repr(end_user))

    def test_an_expired_token(self):
        self.assert_refused(self.token(exp=int(time.time()) - 120), log_level="info")

    def test_a_token_that_expired_within_the_clocks_leeway(self):
        token = self.token(exp=int(time.time()) - 10)
        self.assertEqual(end_users.verify_end_user_token(self.llmclient, token).user_id, USER_ID)

    def test_invalid_tokens(self):
        header = "eyJhbGciOiJub25lIn0"
        payload = self.token().split(".")[1]
        tokens = {
            "not a jwt": "not-a-token",
            "another secret's signature": self.token(key=secrets.token_hex(32)),
            "no signature": f"{header}.{payload}.",
            "another algorithm": self.token(algorithm="HS512"),
            "no expiration": self.token(exp=None),
            "valid for too long": self.token(exp=int(time.time()) + 7200),
            "no user": self.token(sub=None),
            "an empty user": self.token(sub=" "),
            "a user id that is too long": self.token(sub="x" * 256),
            "an unexpected audience": self.token(aud=AUDIENCE),
        }
        for problem, token in tokens.items():
            with self.subTest(problem=problem):
                self.assert_refused(token)

    def test_the_audience(self):
        self.configure(authentication_secret=self.secret, authentication_audience=AUDIENCE)
        self.assertEqual(end_users.verify_end_user_token(self.llmclient, self.token(aud=AUDIENCE)).user_id, USER_ID)
        self.assert_refused(self.token(aud="another-application"))
        self.assert_refused(self.token())

    def test_without_a_usable_secret_no_token_is_valid(self):
        """An LLMClient whose Secret was deleted, or has a short value, refuses every token."""
        self.configure(authentication_secret=None)
        self.assert_refused(self.token(), log_level="error")
        self.configure(authentication_secret=self.secret)
        with patch.object(Secret, "get_secret", return_value="short"):
            self.assert_refused(self.token(key="short"), log_level="error")


class TestIssuerTokens(EndUserTestCase):
    """Test tokens of an identity provider."""

    private_key: rsa.RSAPrivateKey

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        super().setUp()
        # the keys are cached by issuer, so each test has its own.
        self.issuer = f"https://login-{secrets.token_hex(8)}.example.com/"
        self.configure(authentication_issuer=self.issuer, authentication_audience=AUDIENCE)
        self.configuration: object = {"issuer": self.issuer, "jwks_uri": f"{self.issuer}keys"}
        self.key_set: SmarterDictType = {"keys": [self.public_key(KEY_ID)]}
        self.status = HTTPStatus.OK.value
        self.fetched: list[str] = []
        patcher = patch(f"{MODULE}.identity_provider.fetch", side_effect=self.fetch)
        patcher.start()
        self.addCleanup(patcher.stop)

    def public_key(self, key_id: str, **changes) -> SmarterDictType:
        key = json.loads(RSAAlgorithm.to_jwk(self.private_key.public_key()))
        return {**key, "kid": key_id, "use": "sig", **changes}

    def fetch(self, url: str, **kwargs) -> SafeResponse:
        """Answer as the identity provider does."""
        self.fetched.append(url)
        self.assertEqual(kwargs["timeout"], end_users.IDENTITY_PROVIDER_TIMEOUT)
        is_configuration = url == f"{self.issuer}.well-known/openid-configuration"
        document = self.configuration if is_configuration else self.key_set
        return SafeResponse(url=url, status_code=self.status, headers={}, content=json.dumps(document).encode())

    def issuer_token(self, key_id: str = KEY_ID, **changes) -> str:
        claims = {"iss": self.issuer, "aud": AUDIENCE, **changes}
        return self.token(key=self.private_key, algorithm="RS256", headers={"kid": key_id}, **claims)

    def test_a_valid_token(self):
        # a provider chooses its tokens' lifetimes.
        token = self.issuer_token(exp=int(time.time()) + 7200)
        self.assertEqual(end_users.verify_end_user_token(self.llmclient, token).user_id, USER_ID)
        self.assertEqual(len(self.fetched), 2)

    def test_the_keys_are_cached(self):
        end_users.verify_end_user_token(self.llmclient, self.issuer_token())
        end_users.verify_end_user_token(self.llmclient, self.issuer_token())
        self.assertEqual(len(self.fetched), 2)

    def test_replaced_keys_are_read_again(self):
        end_users.verify_end_user_token(self.llmclient, self.issuer_token())
        self.key_set = {"keys": [self.public_key("key-2")]}
        self.assertEqual(end_users.verify_end_user_token(self.llmclient, self.issuer_token("key-2")).user_id, USER_ID)
        self.assertEqual(len(self.fetched), 4)

    def test_unknown_keys_do_not_call_the_provider_each_time(self):
        for number in range(3):
            self.assert_refused(self.issuer_token(f"made-up-{number}"))
        self.assertEqual(len(self.fetched), 4)

    def test_a_token_without_a_key_id(self):
        """It is the provider's only key's, or refused."""
        claims = self.claims(iss=self.issuer, aud=AUDIENCE)
        token = jwt.encode(claims, self.private_key, algorithm="RS256")
        self.key_set["keys"].append(self.public_key("key-for-encryption", use="enc"))
        self.key_set["keys"].append("not a key")
        self.assertEqual(end_users.verify_end_user_token(self.llmclient, token).user_id, USER_ID)
        self.assertIsNone(
            end_users.find_signing_key({"keys": [self.public_key("key-1"), self.public_key("key-2")]}, None)
        )

    def test_invalid_tokens(self):
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        claims = self.claims(iss=self.issuer, aud=AUDIENCE)
        headers = {"kid": KEY_ID}
        tokens = {
            "not a jwt": "not-a-token",
            "another issuer": self.issuer_token(iss="https://evil.example.com/"),
            "another application": self.issuer_token(aud="another-application"),
            "no issuer": self.issuer_token(iss=None),
            "no audience": self.issuer_token(aud=None),
            "no user": self.issuer_token(sub=None),
            "another key's signature": jwt.encode(claims, other_key, algorithm="RS256", headers=headers),
            # a key that anyone can read must not work as a shared secret.
            "a shared secret's algorithm": jwt.encode(claims, secrets.token_hex(32), "HS256", headers=headers),
        }
        for problem, token in tokens.items():
            with self.subTest(problem=problem):
                self.assert_refused(token)

    def test_an_unusable_identity_provider(self):
        configurations: dict[str, object] = {
            "another issuer's": {"issuer": "https://evil.example.com/", "jwks_uri": f"{self.issuer}keys"},
            "no url of keys": {"issuer": self.issuer},
            "not an object": [],
        }
        for problem, configuration in configurations.items():
            with self.subTest(problem=problem):
                self.configuration = configuration
                self.assert_refused(self.issuer_token(), log_level="error")

    def test_an_identity_provider_that_fails(self):
        """A failure refuses the token, and isn't cached."""
        self.status = HTTPStatus.BAD_GATEWAY.value
        self.assert_refused(self.issuer_token(), log_level="error")
        with patch(f"{MODULE}.identity_provider.fetch", side_effect=SafeHttpError("timed out")):
            self.assert_refused(self.issuer_token(), log_level="error")
        self.status = HTTPStatus.OK.value
        self.assertEqual(end_users.verify_end_user_token(self.llmclient, self.issuer_token()).user_id, USER_ID)

    def test_an_issuer_without_an_audience(self):
        self.configure(authentication_issuer=self.issuer)
        self.assert_refused(self.issuer_token(), log_level="error")


class TestAuthenticateEndUser(EndUserTestCase):
    """Test the three modes."""

    def authenticate(self, mode: str, token: str = "", is_platform_request: bool = False):
        self.configure(authentication_mode=mode, authentication_secret=self.secret)
        headers = {end_users.END_USER_TOKEN_HEADER: token} if token else {}
        request = RequestFactory().post("/prompt/", headers=headers)
        return end_users.authenticate_end_user(request, self.llmclient, is_platform_request=is_platform_request)

    def test_anonymous_ignores_the_token(self):
        self.assertIsNone(self.authenticate("anonymous"))
        self.assertIsNone(self.authenticate("anonymous", "not-a-token"))

    def test_optional(self):
        self.assertIsNone(self.authenticate("optional"))
        end_user = self.authenticate("optional", self.token())
        assert end_user is not None
        self.assertEqual(end_user.user_id, USER_ID)
        with self.assertRaises(end_users.PromptChatApiUnauthorizedError):
            self.authenticate("optional", "not-a-token")

    def test_required(self):
        self.assertIsNotNone(self.authenticate("required", self.token()))
        with self.assertRaises(end_users.PromptChatApiUnauthorizedError):
            self.authenticate("required")
        with self.assertRaises(end_users.PromptChatApiUnauthorizedError):
            self.authenticate("required", "not-a-token")

    def test_a_platform_user_needs_no_token(self):
        """But one that is sent must be valid."""
        self.assertIsNone(self.authenticate("required", is_platform_request=True))
        self.assertIsNotNone(self.authenticate("required", self.token(), is_platform_request=True))
        with self.assertRaises(end_users.PromptChatApiUnauthorizedError):
            self.authenticate("required", "not-a-token", is_platform_request=True)
