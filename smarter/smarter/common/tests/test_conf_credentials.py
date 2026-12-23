"""
Test smarter.common.conf.credentials, Settings.check_restricted_worker_credentials() and Settings.check_pod_credentials().

Each credential says which kinds of pod hold it (ADR-038, phase 3). The tool worker and the Extension worker must hold
no credential but their own Redis user's password (ADR-038, phase 2), and the keys of their own queue's tool calls
(issue #1293).
"""

import json
import os
from typing import Optional
from unittest.mock import PropertyMock, patch

from cryptography.fernet import Fernet
from pydantic import BaseModel, HttpUrl, SecretStr

from smarter.apps.backoffice.provider.const import BUILTIN_PROVIDER_API_KEY_SECRET_NAMES
from smarter.common.conf import Settings
from smarter.common.conf.credentials import (
    CHART_CREDENTIALS_PATH,
    NOT_CREDENTIALS,
    credential_holders,
    credential_holders_by_variable,
    embeds_password,
    forbidden_credentials,
    holds_text,
    is_credential,
    is_named_like_a_credential,
    may_hold,
    misdeclared_credentials,
    render_chart_credentials,
    restricted_workers_may_hold,
)
from smarter.common.const import SmarterKubernetesPodKinds, SmarterPodCapabilities
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase

TOOL_CALL_KEY = Fernet.generate_key().decode("ascii")
"""A key of the tools queue's tool calls, for the tests."""

RESTRICTED_WORKER_ENVIRONMENT = {
    "SMARTER_DATABASE_UNAVAILABLE": "true",
    "SMARTER_SUBSYSTEM_REDIS_USERNAME": "tools",
    "SMARTER_SUBSYSTEM_REDIS_PASSWORD": "a-redis-password",
    "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS": TOOL_CALL_KEY,
}
"""The tool worker's whole environment, as the Helm chart's smarter.toolWorkerEnv gives it: no other credential."""

EXTENSION_WORKER_ENVIRONMENT = {
    "SMARTER_DATABASE_UNAVAILABLE": "true",
    "SMARTER_APP_TOOLS_WORKER_QUEUE": "extensions_celery_task_queue",
    "SMARTER_SUBSYSTEM_REDIS_USERNAME": "extensions",
    "SMARTER_SUBSYSTEM_REDIS_PASSWORD": "a-redis-password",
    "SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS": Fernet.generate_key().decode("ascii"),
}
"""The Extension worker's whole environment: its own queue, Redis user and tool-call keys."""


class _SettingsWithMistakes(BaseModel):
    """Settings as a contributor might add them, with each mistake that ADR-007 forbids, and their correct forms."""

    subsystem_widget_password: str = ""
    subsystem_widget_api_key: Optional[str] = None
    subsystem_widget_token: Optional[SecretStr] = None
    subsystem_widget_cache_url: str = "redis://widget:a-password@redis:6379/1"
    subsystem_widget_docs_url: HttpUrl = HttpUrl("https://docs.example.com/")
    subsystem_widget_max_tokens: int = 100
    app_widget_secret_enable: bool = True
    subsystem_widget_endpoint: str = ""


class TestSensitiveValues(SmarterTestBase):
    """Every setting whose name or value says credential is a SecretStr (ADR-007, "Sensitive values"; issue #1079)."""

    def test_every_credential_is_a_secret_str(self):
        """Today's settings follow the rule, by their defaults and by their values in this environment."""
        self.assertEqual(misdeclared_credentials(Settings), [])
        self.assertEqual(
            misdeclared_credentials(Settings, Settings()),
            [],
            "Declare each of these as SecretStr, with HeldBy(...), or add it to NOT_CREDENTIALS with the reason.",
        )

    def test_a_credential_added_as_str_fails(self):
        """A credential added as str, or a url with a password in it, is caught; the correct forms aren't."""
        self.assertEqual(
            misdeclared_credentials(_SettingsWithMistakes),
            ["subsystem_widget_api_key", "subsystem_widget_cache_url", "subsystem_widget_password"],
        )
        settings = _SettingsWithMistakes(
            subsystem_widget_endpoint="https://widget:another-password@widget.example.com/"
        )
        self.assertIn("subsystem_widget_endpoint", misdeclared_credentials(_SettingsWithMistakes, settings))

    def test_is_named_like_a_credential(self):
        """Whole words of the name count, and a trailing _key."""
        for name in (
            "subsystem_smtp_password",
            "django_secret_key",
            "github_token",
            "account_manager_api_key",
            "aws_secret_access_key",
            "subsystem_social_auth_github_key",
            "subsystem_sentry_dsn",
            "subsystem_widget_credentials",
        ):
            with self.subTest(name=name):
                self.assertTrue(is_named_like_a_credential(name))
        for name in ("llm_default_max_tokens", "bootstrap_secrets_dir", "subsystem_redis_username", "keystone_url"):
            with self.subTest(name=name):
                self.assertFalse(is_named_like_a_credential(name))

    def test_holds_text(self):
        """Str and Optional[str] can be text; bool, int and SecretStr can't."""
        fields = _SettingsWithMistakes.model_fields
        self.assertTrue(holds_text(fields["subsystem_widget_password"]))
        self.assertTrue(holds_text(fields["subsystem_widget_api_key"]))
        self.assertFalse(holds_text(fields["subsystem_widget_token"]))
        self.assertFalse(holds_text(fields["subsystem_widget_max_tokens"]))
        self.assertFalse(holds_text(fields["app_widget_secret_enable"]))

    def test_embeds_password(self):
        """Only a url whose user info has a password embeds one."""
        self.assertTrue(embeds_password("redis://user:a-password@redis:6379/1"))
        self.assertTrue(embeds_password(HttpUrl("https://user:a-password@example.com/")))
        self.assertFalse(embeds_password("redis://redis:6379/1"))
        self.assertFalse(embeds_password("https://user@example.com/"))
        self.assertFalse(embeds_password("not a url"))
        self.assertFalse(embeds_password(None))
        self.assertFalse(embeds_password(SecretStr("redis://user:a-password@redis:6379/1")))
        self.assertFalse(embeds_password(42))

    def test_the_exceptions_are_real_settings(self):
        """Each exception names a setting that exists, isn't a SecretStr, and says why."""
        for name, reason in NOT_CREDENTIALS.items():
            with self.subTest(setting=name):
                self.assertIn(name, Settings.model_fields)
                self.assertFalse(is_credential(Settings.model_fields[name]))
                self.assertTrue(reason.strip())


class TestCredentials(SmarterTestBase):
    """Every SecretStr setting is a credential; only the marked ones may be held by the restricted workers."""

    def test_is_credential(self):
        """A SecretStr or Optional[SecretStr] setting is a credential; any other type isn't."""
        fields = Settings.model_fields
        # SecretStr, and Optional[SecretStr].
        self.assertTrue(is_credential(fields["platform_fernet_encryption_key"]))
        self.assertTrue(is_credential(fields["github_token"]))
        self.assertFalse(is_credential(fields["subsystem_redis_username"]))

    def test_only_the_redis_password_is_allowed(self):
        """Of every credential, the restricted workers may hold only their own Redis user's password."""
        allowed = []
        for name, field in Settings.model_fields.items():
            if is_credential(field) and restricted_workers_may_hold(field):
                allowed.append(name)
        self.assertEqual(allowed, ["subsystem_redis_password"])

    def test_forbidden_credentials(self):
        """A credential counts when its variable has a value; the Redis password, a placeholder or an empty one don't."""
        settings = Settings()
        environ = {
            "SMARTER_SUBSYSTEM_REDIS_PASSWORD": "a-redis-password",
            "SMARTER_APP_PROVIDER_OPENAI_API_KEY": "sk-test",
            "AWS_SECRET_ACCESS_KEY": "an-aws-secret",
            "SMARTER_SUBSYSTEM_SQL_PASSWORD": "SET-ME-PLEASE",
            "SMARTER_GITHUB_TOKEN": "  ",
        }
        # a Provider's key has no setting, so it isn't a credential that a pod holds.
        self.assertEqual(forbidden_credentials(settings, environ), ["aws_secret_access_key"])
        self.assertEqual(forbidden_credentials(settings, RESTRICTED_WORKER_ENVIRONMENT), [])
        self.assertEqual(forbidden_credentials(settings, environ, SmarterKubernetesPodKinds.JOB_INIT), [])


class TestHolders(SmarterTestBase):
    """Each credential says which kinds of pod hold it, and the chart's copy of that says the same."""

    def test_every_credential_says_who_holds_it(self):
        """A new SecretStr setting without HeldBy fails here, rather than reach every pod, or none, silently."""
        for name, field in Settings.model_fields.items():
            if not is_credential(field):
                continue
            with self.subTest(credential=name):
                holders = credential_holders(field)
                self.assertIsNotNone(holders, f"{name} needs HeldBy(...) in its annotation.")
                assert holders is not None
                self.assertLessEqual(holders, set(SmarterKubernetesPodKinds.all))

    def test_the_pod_kinds(self):
        """Every kind has a label, and has a database unless it is a restricted worker."""
        self.assertEqual(SmarterKubernetesPodKinds.all, list(SmarterKubernetesPodKinds.labels))
        expected = [kind for kind in SmarterKubernetesPodKinds.all if kind not in SmarterKubernetesPodKinds.restricted]
        self.assertEqual(SmarterKubernetesPodKinds.with_database, expected)
        self.assertLessEqual(
            set(SmarterKubernetesPodKinds.platform_database_users), set(SmarterKubernetesPodKinds.with_database)
        )

    def test_the_capabilities(self):
        """
        Each capability names known kinds of pod with a database; Beat and the migrate Job have only its password.

        The two tool-call capabilities each add one restricted worker, the one that runs their calls, and no other.
        """
        capabilities = {
            name: value
            for name, value in vars(SmarterPodCapabilities).items()
            if not name.startswith("_") and isinstance(value, list)
        }
        self.assertEqual(
            set(capabilities),
            {
                "smarter_secrets",
                "signing",
                "email",
                "aws",
                "job_logs",
                "slack_activity",
                "slack_actions",
                "database_admin",
                "tool_calls",
                "extension_calls",
                "edge_origin",
            },
        )
        runs_the_calls = {
            "tool_calls": SmarterKubernetesPodKinds.WORKER_TOOLS,
            "extension_calls": SmarterKubernetesPodKinds.WORKER_EXTENSIONS,
        }
        for name, kinds in capabilities.items():
            with self.subTest(capability=name):
                with_database = set(kinds)
                if name in runs_the_calls:
                    self.assertIn(runs_the_calls[name], with_database)
                    with_database.discard(runs_the_calls[name])
                self.assertLessEqual(with_database, set(SmarterKubernetesPodKinds.with_database))
                self.assertNotIn(SmarterKubernetesPodKinds.BEAT, kinds)
                self.assertNotIn(SmarterKubernetesPodKinds.JOB_MIGRATE, kinds)

    def test_each_credential_follows_its_capability(self):
        """The Fernet key decrypts Smarter Secrets, the Django key signs, SMTP's credentials send email."""
        fields = Settings.model_fields
        expected = {
            "platform_fernet_encryption_key": SmarterPodCapabilities.smarter_secrets,
            "django_secret_key": SmarterPodCapabilities.signing,
            "subsystem_smtp_password": SmarterPodCapabilities.email,
            "subsystem_smtp_username": SmarterPodCapabilities.email,
            "aws_access_key_id": SmarterPodCapabilities.aws,
            "subsystem_slack_bot_token": SmarterPodCapabilities.job_logs + SmarterPodCapabilities.slack_activity,
            "subsystem_sql_root_password": SmarterPodCapabilities.database_admin,
            "platform_edge_origin_secrets": SmarterPodCapabilities.edge_origin,
        }
        for name, kinds in expected.items():
            with self.subTest(credential=name):
                self.assertEqual(credential_holders(fields[name]), frozenset(kinds))
        # the backup Job emails its own result, so it holds SMTP's credentials, but signs nothing.
        self.assertIn(SmarterKubernetesPodKinds.JOB_BACKUP, SmarterPodCapabilities.email)
        self.assertNotIn(SmarterKubernetesPodKinds.JOB_BACKUP, SmarterPodCapabilities.signing)

    def test_the_backup_job(self):
        """The backup Job dumps the database, saves it to S3, and emails and posts its result: no more (#1084)."""
        held_by_backup = []
        for name, field in Settings.model_fields.items():
            if is_credential(field) and may_hold(field, SmarterKubernetesPodKinds.JOB_BACKUP):
                held_by_backup.append(name)
        expected = [
            "aws_access_key_id",
            "aws_secret_access_key",
            "subsystem_redis_password",
            "subsystem_slack_bot_token",
            "subsystem_smtp_password",
            "subsystem_smtp_username",
            "subsystem_sql_backup_password",
            "subsystem_sql_password",
            "subsystem_sql_root_password",
        ]
        self.assertEqual(sorted(held_by_backup), expected)

    def test_the_chart_only_credentials(self):
        """The backup account's password and the Slack app token are settings, so that the map says who holds them."""
        fields = Settings.model_fields
        self.assertEqual(
            credential_holders(fields["subsystem_sql_backup_password"]),
            frozenset(
                {
                    SmarterKubernetesPodKinds.JOB_INIT,
                    SmarterKubernetesPodKinds.JOB_BACKUP,
                    SmarterKubernetesPodKinds.BASTION,
                }
            ),
        )
        # only the Slack bot, which isn't a kind of Smarter pod, holds the app token.
        self.assertEqual(credential_holders(fields["subsystem_slack_app_token"]), frozenset())
        holders = credential_holders_by_variable(Settings)
        self.assertEqual(holders["SMARTER_SUBSYSTEM_SLACK_APP_TOKEN"], [])
        self.assertEqual(holders["SMARTER_SUBSYSTEM_SQL_BACKUP_PASSWORD"], ["bastion", "job-backup", "job-init"])

    def test_phase_0s_findings(self):
        """The init Job alone holds the admin password; beat holds only the database's and Redis's passwords."""
        fields = Settings.model_fields
        self.assertEqual(
            credential_holders(fields["platform_admin_password"]), frozenset({SmarterKubernetesPodKinds.JOB_INIT})
        )
        self.assertEqual(
            credential_holders(fields["subsystem_social_auth_github_secret"]),
            frozenset({SmarterKubernetesPodKinds.API}),
        )
        held_by_beat = []
        for name, field in fields.items():
            if is_credential(field) and may_hold(field, SmarterKubernetesPodKinds.BEAT):
                held_by_beat.append(name)
        self.assertEqual(sorted(held_by_beat), ["subsystem_redis_password", "subsystem_sql_password"])
        # the workers sign account contacts' unsubscribe links, which the app verifies: they need the shared key.
        self.assertTrue(may_hold(fields["django_secret_key"], SmarterKubernetesPodKinds.WORKER))
        self.assertFalse(may_hold(fields["django_secret_key"], SmarterKubernetesPodKinds.JOB_MIGRATE))

    def test_a_credential_with_a_smarter_secret_has_no_setting(self):
        """A built-in Provider's key has its Smarter Secret as its only source: no setting reads it (issue #1099)."""
        for secret_name in BUILTIN_PROVIDER_API_KEY_SECRET_NAMES.values():
            with self.subTest(secret=secret_name):
                for name in Settings.model_fields:
                    self.assertFalse(name.endswith(secret_name), name)

    def test_the_committed_file_is_current(self):
        """Credentials.json, which make chart-credentials copies into the Helm chart, matches the settings."""
        with open(CHART_CREDENTIALS_PATH, encoding="utf-8") as f:
            committed = f.read()
        self.assertEqual(committed, render_chart_credentials(Settings), "Run `make chart-credentials`, and commit.")
        holders = json.loads(committed)
        self.assertEqual(holders, credential_holders_by_variable(Settings))
        self.assertEqual(holders["SMARTER_STRIPE_LIVE_SECRET_KEY"], [])


class TestPodCredentials(SmarterTestBase):
    """Outside the local environment, a pod reports the credentials that it holds but doesn't use, and starts."""

    def check(self, environment: dict[str, str]):
        """Build the settings from an environment, then run the check as if outside the local environment."""
        with patch.dict(os.environ, environment, clear=True):
            settings = Settings()
            with patch.object(Settings, "environment_is_local", new_callable=PropertyMock, return_value=False):
                settings.check_pod_credentials()

    def test_an_extra_credential_is_reported_by_name(self):
        environment = {"SERVICE_TYPE": "beat", "GITHUB_TOKEN": "sk-test-value"}
        with self.assertLogs("smarter.common.conf.settings", level="ERROR") as logs:
            self.check(environment)
        self.assertIn("Celery Beat holds credentials that it doesn't use", logs.output[0])
        self.assertIn("github_token", logs.output[0])
        self.assertNotIn("sk-test-value", logs.output[0])

    def test_a_pod_with_only_its_own_credentials_logs_nothing(self):
        environment = {"SERVICE_TYPE": "beat", "SMARTER_SUBSYSTEM_SQL_PASSWORD": "a-database-password"}
        with patch("smarter.common.conf.settings.logger") as logger:
            self.check(environment)
        logger.error.assert_not_called()

    def test_a_process_of_no_known_kind_is_left_alone(self):
        with patch("smarter.common.conf.settings.logger") as logger:
            self.check({"SMARTER_APP_PROVIDER_OPENAI_API_KEY": "sk-test-value"})
        logger.error.assert_not_called()

    def test_beat_needs_no_django_secret_key(self):
        """Beat signs nothing, so it starts without the platform's key, with a random one of its own."""
        with patch.dict(os.environ, {"SERVICE_TYPE": "beat"}, clear=True):
            settings = Settings()
            with patch.object(Settings, "environment_is_local", new_callable=PropertyMock, return_value=False):
                settings.require_django_secret_key()


class TestRestrictedWorkerCredentials(SmarterTestBase):
    """Settings refuses to start a restricted worker that was given a credential, and leaves every other process alone."""

    def test_a_restricted_worker_with_only_its_redis_password_starts(self):
        """The environment that the Helm chart gives a restricted worker is accepted."""
        with patch.dict(os.environ, RESTRICTED_WORKER_ENVIRONMENT, clear=True):
            settings = Settings()
        self.assertTrue(settings.database_unavailable)

    def test_a_restricted_worker_with_another_credential_is_refused(self):
        """A restricted worker given e.g. a provider's SmarterKubernetesPodKinds.API key refuses to start, naming the setting, not its value."""
        environment = {**RESTRICTED_WORKER_ENVIRONMENT, "GITHUB_TOKEN": "sk-test-value"}
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(SmarterConfigurationError) as raised:
                Settings()
        message = str(raised.exception)
        self.assertIn("github_token", message)
        self.assertNotIn("sk-test-value", message)
        self.assertNotIn("a-redis-password", message)

    def test_the_extension_worker_with_its_own_keys_starts(self):
        """The Extension worker starts with its Redis password and its own queue's keys (issue #1293)."""
        with patch.dict(os.environ, EXTENSION_WORKER_ENVIRONMENT, clear=True):
            settings = Settings()
        self.assertTrue(settings.is_extension_worker)

    def test_a_restricted_worker_without_its_keys_is_refused(self):
        """A restricted worker without its queue's keys refuses to start, naming the variable (issue #1293)."""
        environment = dict(RESTRICTED_WORKER_ENVIRONMENT)
        environment.pop("SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS")
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(SmarterConfigurationError) as raised:
                Settings()
        self.assertIn("SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS is not set", str(raised.exception))
        environment = dict(EXTENSION_WORKER_ENVIRONMENT)
        environment.pop("SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS")
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(SmarterConfigurationError) as raised:
                Settings()
        self.assertIn("SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS is not set", str(raised.exception))

    def test_a_restricted_worker_with_the_other_workers_keys_is_refused(self):
        """Neither restricted worker may hold the other's keys, which would let it read the other's calls."""
        environment = {**EXTENSION_WORKER_ENVIRONMENT, "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS": TOOL_CALL_KEY}
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(SmarterConfigurationError) as raised:
                Settings()
        message = str(raised.exception)
        self.assertIn("app_llmtool_tool_call_encryption_keys", message)
        self.assertNotIn(TOOL_CALL_KEY, message)

    def test_each_restricted_worker_holds_only_its_own_keys(self):
        """The tool worker may hold the tools queue's keys, the Extension worker the Extensions queue's, not the other's."""
        fields = Settings.model_fields
        tool_keys = fields["app_llmtool_tool_call_encryption_keys"]
        extension_keys = fields["app_llmtool_extension_call_encryption_keys"]
        self.assertTrue(may_hold(tool_keys, SmarterKubernetesPodKinds.WORKER_TOOLS))
        self.assertFalse(may_hold(tool_keys, SmarterKubernetesPodKinds.WORKER_EXTENSIONS))
        self.assertTrue(may_hold(extension_keys, SmarterKubernetesPodKinds.WORKER_EXTENSIONS))
        self.assertFalse(may_hold(extension_keys, SmarterKubernetesPodKinds.WORKER_TOOLS))
        for kind in (SmarterKubernetesPodKinds.API, SmarterKubernetesPodKinds.WORKER):
            self.assertTrue(may_hold(tool_keys, kind))
            self.assertTrue(may_hold(extension_keys, kind))

    def test_other_processes_are_left_alone(self):
        """A process with the database, e.g. the api server, may hold every credential."""
        environment = {"SMARTER_APP_PROVIDER_OPENAI_API_KEY": "sk-test-value"}
        with patch.dict(os.environ, environment, clear=True):
            settings = Settings()
        self.assertFalse(settings.database_unavailable)
