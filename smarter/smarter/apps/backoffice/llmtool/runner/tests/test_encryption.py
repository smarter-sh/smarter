"""Test :mod:`smarter.apps.backoffice.llmtool.runner.encryption`, which encrypts tool calls and their results in Redis."""

from contextlib import contextmanager
from typing import Optional
from unittest import mock

from cryptography.fernet import Fernet
from django_redis import get_redis_connection
from pydantic import SecretStr

from smarter.apps.backoffice.llmtool.runner.encryption import (
    CALL_KEY_PREFIX,
    SmarterToolCallEncryptionError,
    SmarterToolCallKeyClaimedError,
    call_key_name,
    claim_call,
    decrypt_for_queue,
    decrypt_result,
    discard_call,
    encrypt_for_queue,
    encrypt_result,
    key_setting_for_queue,
    keys_for_queue,
    seal_call,
)
from smarter.common.conf import smarter_settings
from smarter.common.conf.settings import Settings
from smarter.common.conf.settings.security import validated_fernet_keys
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase

TOOLS_QUEUE = smarter_settings.app_tools_tasks_celery_task_queue
EXTENSIONS_QUEUE = smarter_settings.app_extensions_tasks_celery_task_queue
CALL = '{"kind": "http", "url": "https://api.example.com/?key=the-credential"}'


@contextmanager
def queue_keys(tool_keys: Optional[str], extension_keys: Optional[str]):
    """
    Give the settings the tool-call keys given, as their environment variables would.

    The settings are frozen, so their class is patched.

    :param tool_keys: The tools queue's keys, separated by commas, or None.
    :param extension_keys: The Extensions queue's keys, or None.
    """
    tool_value = SecretStr(tool_keys) if tool_keys else None
    extension_value = SecretStr(extension_keys) if extension_keys else None
    with (
        mock.patch.object(
            Settings,
            "app_llmtool_tool_call_encryption_keys",
            new_callable=mock.PropertyMock,
            return_value=tool_value,
            create=True,
        ),
        mock.patch.object(
            Settings,
            "app_llmtool_extension_call_encryption_keys",
            new_callable=mock.PropertyMock,
            return_value=extension_value,
            create=True,
        ),
    ):
        yield


class TestToolCallEncryption(SmarterTestBase):
    """Test that a tool call is encrypted with its queue's keys, and that only those keys open it."""

    tool_key: str
    extension_key: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tool_key = Fernet.generate_key().decode("ascii")
        cls.extension_key = Fernet.generate_key().decode("ascii")

    def test_round_trip_holds_no_plaintext(self):
        """A call comes back as it was sent, and its token holds none of it."""
        with queue_keys(self.tool_key, self.extension_key):
            token = encrypt_for_queue(TOOLS_QUEUE, CALL)
            self.assertNotIn("the-credential", token)
            self.assertNotIn("api.example.com", token)
            self.assertEqual(decrypt_for_queue(TOOLS_QUEUE, token), CALL)

    def test_each_queue_has_its_own_keys(self):
        """A call encrypted for one worker's queue can't be read with the other worker's keys."""
        with queue_keys(self.tool_key, self.extension_key):
            self.assertEqual(keys_for_queue(EXTENSIONS_QUEUE).get_secret_value(), self.extension_key)  # type: ignore[union-attr]
            self.assertEqual(keys_for_queue(TOOLS_QUEUE).get_secret_value(), self.tool_key)  # type: ignore[union-attr]
            token = encrypt_for_queue(EXTENSIONS_QUEUE, CALL)
            with self.assertRaises(SmarterToolCallEncryptionError) as raised:
                decrypt_for_queue(TOOLS_QUEUE, token)
        self.assertIn("SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS", str(raised.exception))

    def test_rotation(self):
        """With a new key in front, the new key encrypts, and a call encrypted with the old one is still read."""
        new_key = Fernet.generate_key().decode("ascii")
        with queue_keys(self.tool_key, self.extension_key):
            old_token = encrypt_for_queue(TOOLS_QUEUE, CALL)
        with queue_keys(f"{new_key},{self.tool_key}", self.extension_key):
            self.assertEqual(decrypt_for_queue(TOOLS_QUEUE, old_token), CALL)
            new_token = encrypt_for_queue(TOOLS_QUEUE, CALL)
        with queue_keys(new_key, self.extension_key):
            self.assertEqual(decrypt_for_queue(TOOLS_QUEUE, new_token), CALL)
            with self.assertRaises(SmarterToolCallEncryptionError):
                decrypt_for_queue(TOOLS_QUEUE, old_token)

    def test_a_queue_without_keys(self):
        """Without its keys, a queue's calls can be neither sent nor read, and the error names the setting."""
        with queue_keys(None, self.extension_key):
            with self.assertRaises(SmarterToolCallEncryptionError) as raised:
                encrypt_for_queue(TOOLS_QUEUE, CALL)
        self.assertIn("SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS is not set", str(raised.exception))
        with queue_keys(self.tool_key, None):
            with self.assertRaises(SmarterToolCallEncryptionError):
                decrypt_for_queue(EXTENSIONS_QUEUE, "not-a-token")

    def test_not_a_token(self):
        """Text that isn't a token, e.g. a call sent in the clear, is refused."""
        with queue_keys(self.tool_key, self.extension_key):
            with self.assertRaises(SmarterToolCallEncryptionError):
                decrypt_for_queue(TOOLS_QUEUE, CALL)
            with self.assertRaises(SmarterToolCallEncryptionError):
                decrypt_for_queue(TOOLS_QUEUE, "ü")

    def test_key_setting_for_queue(self):
        """Each queue's error names its own environment variable."""
        self.assertEqual(key_setting_for_queue(TOOLS_QUEUE), "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS")
        self.assertEqual(key_setting_for_queue(EXTENSIONS_QUEUE), "SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS")


class TestPerCallKeys(SmarterTestBase):
    """Test that each call has a key of its own, stored in Redis for its worker to claim once (issue #1304)."""

    def test_sealed_call_holds_no_plaintext(self):
        """The sealed call, and its key as Redis stores it, hold neither the call nor the key in the clear."""
        call = seal_call(TOOLS_QUEUE, CALL, 60)
        self.addCleanup(discard_call, TOOLS_QUEUE, call)
        self.assertNotIn("the-credential", call.token)
        connection = get_redis_connection("default")
        name = call_key_name(TOOLS_QUEUE, call.call_id)
        self.assertTrue(name.startswith(f"{CALL_KEY_PREFIX}:{TOOLS_QUEUE}:"))
        stored = connection.get(name)
        assert isinstance(stored, bytes)
        self.assertGreater(connection.ttl(name), 0)
        self.assertLessEqual(connection.ttl(name), 60)
        # the stored key is wrapped with the queue's keys: it opens with them, and isn't the call's key itself.
        key = decrypt_for_queue(TOOLS_QUEUE, stored.decode("ascii"))
        self.assertEqual(Fernet(key.encode("ascii")).decrypt(call.token.encode("ascii")).decode(), CALL)

    def test_claimed_once(self):
        """The worker claims a call's key once, which removes it: a second claim fails."""
        call = seal_call(TOOLS_QUEUE, CALL, 60)
        call_json, cipher = claim_call(TOOLS_QUEUE, call.call_id, call.token)
        self.assertEqual(call_json, CALL)
        self.assertEqual(get_redis_connection("default").exists(call_key_name(TOOLS_QUEUE, call.call_id)), 0)
        with self.assertRaises(SmarterToolCallKeyClaimedError):
            claim_call(TOOLS_QUEUE, call.call_id, call.token)
        # the result is encrypted with the call's key, which the app kept.
        token = encrypt_result(cipher, '{"value": 1}')
        self.assertEqual(decrypt_result(call, token), '{"value": 1}')

    def test_each_call_has_its_own_key(self):
        """One call's key opens neither another call nor its result, and each queue's keys wrap only its own."""
        first = seal_call(TOOLS_QUEUE, CALL, 60)
        second = seal_call(TOOLS_QUEUE, CALL, 60)
        self.addCleanup(discard_call, TOOLS_QUEUE, second)
        self.assertNotEqual(first.call_id, second.call_id)
        with self.assertRaises(SmarterToolCallEncryptionError):
            claim_call(TOOLS_QUEUE, first.call_id, second.token)
        with self.assertRaises(SmarterToolCallEncryptionError):
            decrypt_result(second, encrypt_result(first.cipher, CALL))
        on_extensions = seal_call(EXTENSIONS_QUEUE, CALL, 60)
        self.addCleanup(discard_call, EXTENSIONS_QUEUE, on_extensions)
        with self.assertRaises(SmarterToolCallKeyClaimedError):
            claim_call(TOOLS_QUEUE, on_extensions.call_id, on_extensions.token)

    def test_discarded_call_cannot_be_claimed(self):
        """A call that the app stopped waiting for can't be claimed."""
        call = seal_call(TOOLS_QUEUE, CALL, 60)
        discard_call(TOOLS_QUEUE, call)
        with self.assertRaises(SmarterToolCallKeyClaimedError):
            claim_call(TOOLS_QUEUE, call.call_id, call.token)

    def test_seal_without_the_queues_keys(self):
        """Without its queue's keys, a call isn't sealed, and nothing is stored."""
        with queue_keys(None, None):
            with self.assertRaises(SmarterToolCallEncryptionError):
                seal_call(TOOLS_QUEUE, CALL, 60)

    def test_result_that_is_not_a_token(self):
        """A result that the call's key doesn't open is a decryption failure."""
        call = seal_call(TOOLS_QUEUE, CALL, 60)
        self.addCleanup(discard_call, TOOLS_QUEUE, call)
        for token in ("ü", CALL):
            with self.subTest(token=token):
                with self.assertRaises(SmarterToolCallEncryptionError):
                    decrypt_result(call, token)


class TestValidatedFernetKeys(SmarterTestBase):
    """Test the validation of the tool-call key settings."""

    def test_keys(self):
        """Keys are split on commas, stripped, and checked, and an empty value is None."""
        first = Fernet.generate_key().decode("ascii")
        second = Fernet.generate_key().decode("ascii")
        keys = validated_fernet_keys(f" {first} , {second},", "keys")
        self.assertEqual(keys.get_secret_value(), f"{first},{second}")  # type: ignore[union-attr]
        self.assertEqual(validated_fernet_keys(SecretStr(first), "keys").get_secret_value(), first)  # type: ignore[union-attr]
        self.assertIsNone(validated_fernet_keys("", "keys"))
        self.assertIsNone(validated_fernet_keys(None, "keys"))
        self.assertIsNone(validated_fernet_keys(" , ", "keys"))

    def test_invalid_keys_never_appear_in_the_error(self):
        """A key that isn't a Fernet key is refused by its position, never by its value."""
        good = Fernet.generate_key().decode("ascii")
        with self.assertRaises(SmarterConfigurationError) as raised:
            validated_fernet_keys(f"{good},short-key", "keys")
        self.assertIn("key 2", str(raised.exception))
        self.assertNotIn("short-key", str(raised.exception))
        with self.assertRaises(SmarterConfigurationError):
            validated_fernet_keys(42, "keys")
        with self.assertRaises(SmarterConfigurationError):
            validated_fernet_keys("%%%", "keys")
