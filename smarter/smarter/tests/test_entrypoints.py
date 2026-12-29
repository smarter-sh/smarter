"""
Test the deployment entry points: the per-environment Django settings modules, the ASGI and WSGI applications, the Celery Beat schedule, and the WebSocket consumers.

None of these are imported by the test runner, which runs under
smarter.settings.local, so these tests import them directly. Importing a
settings module does not reconfigure django.conf.settings, but base_aws.py and
alpha.py extend CORS_ALLOWED_ORIGINS in place, and that list object is shared
with the live settings, so every test restores it.
"""

import ast
import asyncio
import importlib
import logging
import os
import re
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Optional
from unittest.mock import patch

from pydantic import SecretStr

import smarter.settings.base as base_settings
from smarter.common.conf import smarter_settings
from smarter.common.conf.const import DEFAULT_MISSING_VALUE
from smarter.common.const import SmarterEnvironments
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase


def fresh_import(module_name: str):
    """Import a module, or re-execute it if a previous test already imported it."""
    if module_name in sys.modules:
        return importlib.reload(sys.modules[module_name])
    return importlib.import_module(module_name)


class TestEnvironmentSettings(SmarterTestBase):
    """Test the settings modules for the AWS-hosted environments."""

    def setUp(self):
        super().setUp()
        self._cors_allowed_origins = list(base_settings.CORS_ALLOWED_ORIGINS)
        self._django_settings_module = os.environ.get("DJANGO_SETTINGS_MODULE")
        # the settings modules only log their configuration when they are not
        # loaded by manage.py, i.e. when they are loaded by an asgi server.
        argv_patcher = patch.object(sys, "argv", ["uvicorn", "smarter.asgi:application"])
        argv_patcher.start()
        self.addCleanup(argv_patcher.stop)

    def tearDown(self):
        base_settings.CORS_ALLOWED_ORIGINS[:] = self._cors_allowed_origins
        if self._django_settings_module is not None:
            os.environ["DJANGO_SETTINGS_MODULE"] = self._django_settings_module
        super().tearDown()

    def test_base_aws(self):
        """Base_aws uses redis, mysql, secure cookies, and trusts Traefik's X-Forwarded-Proto."""
        module = fresh_import("smarter.settings.base_aws")
        self.assertEqual(module.CACHES["default"]["BACKEND"], "django_redis.cache.RedisCache")
        self.assertEqual(module.SESSION_ENGINE, "django.contrib.sessions.backends.cache")
        self.assertEqual(module.CELERY_REDBEAT_REDIS_URL, module.CELERY_BROKER_URL)
        self.assertEqual(module.CELERY_BEAT_SCHEDULER, "redbeat.RedBeatScheduler")
        self.assertEqual(module.DATABASES["default"]["ENGINE"], "django.db.backends.mysql")
        self.assertTrue(module.SESSION_COOKIE_SECURE)
        self.assertTrue(module.SESSION_COOKIE_HTTPONLY)
        self.assertTrue(module.CSRF_COOKIE_SECURE)
        self.assertEqual(module.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertTrue(all(origin.startswith("https://") for origin in module.CSRF_TRUSTED_ORIGINS))
        self.assertIn(f"https://{module.ENVIRONMENT_DOMAIN}", module.CORS_ALLOWED_ORIGINS)
        self.assertIn("CACHES", module.__all__)
        self.assertNotIn("logger", module.__all__)

    def test_cache_and_broker_use_different_redis_databases(self):
        """The cache's Redis database, which cache.clear() flushes, must not hold the Celery queues."""
        module = fresh_import("smarter.settings.base_aws")
        self.assertTrue(module.CACHES["default"]["LOCATION"].endswith(":6379/1"))
        self.assertTrue(module.CELERY_BROKER_URL.endswith(":6379/0"))
        self.assertNotEqual(base_settings.CACHES["default"]["LOCATION"], base_settings.CELERY_BROKER_URL)

    def test_redis_is_not_read_from_unprefixed_variables(self):
        """CACHES_LOCATION and CELERY_BROKER_URL are not Smarter's variables: only DJANGO_* ones set settings."""
        env = {
            "CACHES_LOCATION": "redis://:pw@redis.example.test:6379/1",
            "CELERY_BROKER_URL": "redis://:pw@redis.example.test:6379/0",
        }
        with patch.dict(os.environ, env):
            module = fresh_import("smarter.settings.base_aws")
        self.assertNotIn("redis.example.test", module.CACHES["default"]["LOCATION"])
        self.assertNotIn("redis.example.test", module.CELERY_BROKER_URL)

    def test_sessions_have_their_own_redis_database(self):
        """Cache.clear() on the default cache must not log users out."""
        module = fresh_import("smarter.settings.base_aws")
        self.assertEqual(module.SESSION_CACHE_ALIAS, "sessions")
        self.assertTrue(module.CACHES["sessions"]["LOCATION"].endswith(":6379/2"))
        self.assertEqual(base_settings.SESSION_CACHE_ALIAS, "sessions")
        locations = {
            base_settings.CACHES["default"]["LOCATION"],
            base_settings.CACHES["sessions"]["LOCATION"],
            base_settings.CELERY_BROKER_URL,
        }
        self.assertEqual(len(locations), 3)

    def test_redis_urls_use_the_redis_password(self):
        """The broker's, RedBeat's and the caches' urls carry subsystem_redis_password, not a public default."""
        # the settings are frozen, so the method that base_aws reads the password with is patched, on the class.
        password = SecretStr("GeneratedRedisPassword1")
        with patch.object(type(smarter_settings), "require_redis_password", return_value=password):
            module = fresh_import("smarter.settings.base_aws")
        urls = [
            module.CELERY_BROKER_URL,
            module.CELERY_REDBEAT_REDIS_URL,
            module.CACHES["default"]["LOCATION"],
            module.CACHES["sessions"]["LOCATION"],
        ]
        for url in urls:
            self.assertTrue(url.startswith("redis://:GeneratedRedisPassword1@"), "the url doesn't use the password")
        # the url is a module variable, never a Django setting, so the settings never show the password.
        self.assertNotIn("default_redis_server", module.__all__)

    def test_redis_password_is_quoted_in_the_urls(self):
        """A password with characters that a url reserves is quoted, so that the url still parses."""
        password = SecretStr("pa@ss%word")
        with patch.object(type(smarter_settings), "require_redis_password", return_value=password):
            module = fresh_import("smarter.settings.base_aws")
        self.assertTrue(module.CELERY_BROKER_URL.startswith("redis://:pa%40ss%25word@"))

    def _assert_environment(self, environment: str, domain_fragment: str):
        module = fresh_import(f"smarter.settings.{environment}")
        self.assertEqual(module.environment_name, environment)
        self.assertTrue(module.SOCIAL_AUTH_REDIRECT_IS_HTTPS)
        self.assertEqual(len(module.CORS_ALLOWED_ORIGIN_REGEXES), 3)
        self.assertTrue(any(domain_fragment in regex for regex in module.CORS_ALLOWED_ORIGIN_REGEXES))
        self.assertIn("CORS_ALLOWED_ORIGIN_REGEXES", module.__all__)
        return module

    def test_alpha(self):
        """Alpha also allows the local react dev server."""
        module = self._assert_environment(SmarterEnvironments.ALPHA, r"\.alpha\.")
        self.assertIn("http://localhost:3000", module.CORS_ALLOWED_ORIGINS)

    def test_beta(self):
        self._assert_environment(SmarterEnvironments.BETA, r"\.platform\.smarter\.sh")

    def test_next(self):
        self._assert_environment(SmarterEnvironments.NEXT, r"\.next\.")

    def test_prod(self):
        """Prod allows its own deployed llmclient hosts, and none of another environment's."""
        module = self._assert_environment(SmarterEnvironments.PROD, r"\.platform\.smarter\.sh")
        for environment in (r"\.alpha\.", r"\.beta\.", r"\.next\."):
            self.assertFalse(any(environment in regex for regex in module.CORS_ALLOWED_ORIGIN_REGEXES))
        self.assertTrue(
            any(
                re.match(regex, "https://example.3141-5926-5359.api.smarter.sh")
                for regex in module.CORS_ALLOWED_ORIGIN_REGEXES
            )
        )


class TestLocalCorsOrigins(SmarterTestBase):
    """Test the origins that the local environment allows, :mod:`smarter.settings.base.cors`."""

    def is_allowed(self, origin: str) -> bool:
        """Return whether one of the local environment's patterns matches an origin."""
        return any(re.match(regex, origin) for regex in base_settings.CORS_ALLOWED_ORIGIN_REGEXES)

    def test_local_hosts(self):
        """A deployed LLMClient's host, and a subdomain of any length, may call the platform."""
        self.assertTrue(self.is_allowed("http://example.3141-5926-5359.api.localhost:9357"))
        self.assertTrue(self.is_allowed("http://example.localhost:9357"))
        self.assertTrue(self.is_allowed("http://example.api.localhost:9357"))

    def test_other_hosts(self):
        """A host that only contains a local one may not."""
        self.assertFalse(self.is_allowed("https://api.localhost.example.com:9357"))
        self.assertFalse(self.is_allowed("https://example.com"))


ENVIRONMENT_MODULES = ("local", "alpha", "beta", "next", "prod")
"""The settings modules that DJANGO_SETTINGS_MODULE names, one per environment."""


class TestOverridesInEveryEnvironment(SmarterTestBase):
    """
    The deployment's overrides overwrite Smarter's settings in every environment: base.py, base_aws.py and the environment's module.

    Each test re-executes an environment's module, with an overrides file and DJANGO_* variables of its
    own, then restores the module's namespace.
    """

    def setUp(self):
        super().setUp()
        self._cors_allowed_origins = list(base_settings.CORS_ALLOWED_ORIGINS)
        settings_directory = tempfile.TemporaryDirectory()
        self.addCleanup(settings_directory.cleanup)
        self.settings_file = Path(settings_directory.name) / "settings.yaml"
        argv_patcher = patch.object(sys, "argv", ["uvicorn", "smarter.asgi:application"])
        argv_patcher.start()
        self.addCleanup(argv_patcher.stop)

    def tearDown(self):
        base_settings.CORS_ALLOWED_ORIGINS[:] = self._cors_allowed_origins
        super().tearDown()

    def load(self, environment: str, file_text: str, environ: dict[str, str]) -> SmarterDictType:
        """Re-execute an environment's settings module with this file and these variables, and return its settings."""
        self.settings_file.write_text(file_text, encoding="utf-8")
        variables = {"SMARTER_OVERRIDES_FILE": str(self.settings_file), **environ}
        module = sys.modules.get(f"smarter.settings.{environment}")
        saved = dict(vars(module)) if module else None
        try:
            with patch.dict(os.environ, variables):
                return dict(vars(fresh_import(f"smarter.settings.{environment}")))
        finally:
            if module is not None and saved is not None:
                vars(module).clear()
                vars(module).update(saved)

    def test_the_file_supersedes_every_settings_module(self):
        """
        A setting from base.py (APPEND_SLASH), base_aws.py (SESSION_COOKIE_SAMESITE) and the environment's own module.

        local.py sets SESSION_COOKIE_SAMESITE and SESSION_COOKIE_SECURE itself; the AWS environments inherit them
        from base_aws.py.
        """
        file_text = "APPEND_SLASH: false\nSESSION_COOKIE_SAMESITE: Strict\nSESSION_COOKIE_SECURE: false\n"
        for environment in ENVIRONMENT_MODULES:
            with self.subTest(environment=environment):
                settings = self.load(environment, file_text, {})
                self.assertIs(settings["APPEND_SLASH"], False)
                self.assertEqual(settings["SESSION_COOKIE_SAMESITE"], "Strict")
                self.assertIs(settings["SESSION_COOKIE_SECURE"], False)

    def test_a_variable_supersedes_the_file(self):
        file_text = "SESSION_COOKIE_AGE: 100\n"
        environ = {"DJANGO_SESSION_COOKIE_AGE": "200", "DJANGO_CSRF_COOKIE_SECURE": "true"}
        for environment in ENVIRONMENT_MODULES:
            with self.subTest(environment=environment):
                settings = self.load(environment, file_text, environ)
                self.assertEqual(settings["SESSION_COOKIE_AGE"], 200)
                self.assertIs(settings["CSRF_COOKIE_SECURE"], True)

    def test_the_log_shows_the_values_django_runs_with(self):
        """The environment's module logs its settings after the overrides: here, prod's warning about an insecure cookie."""
        with self.assertLogs("smarter.settings.prod", level=logging.DEBUG) as captured:
            self.load("prod", "", {"DJANGO_SESSION_COOKIE_SECURE": "false"})
        messages = [record.getMessage() for record in captured.records]
        self.assertTrue([message for message in messages if "SESSION_COOKIE_SECURE should be set to True" in message])

    def test_no_setting_is_assigned_after_the_overrides(self):
        """In each environment's module, apply_overrides() comes after every assignment of a setting."""
        for environment in ENVIRONMENT_MODULES:
            with self.subTest(environment=environment):
                # base_settings is the package smarter/settings/base/, so its __init__.py is two levels down.
                settings_directory = Path(base_settings.__file__).parents[1]
                path = settings_directory / f"{environment}.py"
                tree = ast.parse(path.read_text(encoding="utf-8"))
                statements = tree.body
                call_index = None
                for index, statement in enumerate(statements):
                    if ast.unparse(statement) == "apply_overrides(globals())":
                        call_index = index
                self.assertIsNotNone(call_index, f"{path.name} doesn't call apply_overrides(globals()).")
                assert call_index is not None
                self.assertEqual(ast.unparse(statements[call_index + 1]), "log_settings_diagnostics(globals())")
                for statement in statements[call_index + 1 :]:
                    self.assertEqual(settings_assigned_in(statement), [], f"{path.name} sets a setting after them.")


SEQUENCE_MUTATORS = ("append", "extend", "insert", "update", "setdefault", "pop", "remove", "clear")
"""The methods of a list or dict that change a setting in place."""


def settings_assigned_in(statement: ast.stmt) -> list[str]:
    """Return the upper case names that a statement assigns, or changes in place, anywhere inside it."""
    retval = []
    for node in ast.walk(statement):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        for target in targets:
            while isinstance(target, (ast.Subscript, ast.Attribute)):
                target = target.value
            if isinstance(target, ast.Name) and target.id.isupper():
                retval.append(target.id)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if node.func.attr in SEQUENCE_MUTATORS and isinstance(owner, ast.Name) and owner.id.isupper():
                retval.append(owner.id)
    return retval


class TestBaseSettings(SmarterTestBase):
    """Test smarter.settings.base: environment variable overrides and diagnostics."""

    def _reload_preserving(self, module_name: str):
        """Re-execute a settings module, then put its original namespace back."""
        module = sys.modules[module_name]
        saved = dict(vars(module))
        try:
            return dict(vars(importlib.reload(module)))
        finally:
            vars(module).clear()
            vars(module).update(saved)

    def _reload_base_with_secret_key(self, secret_key: str) -> tuple[SmarterDictType, list[str]]:
        """Re-execute the base settings' core module with the given django_secret_key, capturing every log message it emits."""
        with (
            patch.dict(os.environ),
            patch.object(sys, "argv", ["uvicorn", "smarter.asgi:application"]),
            patch(
                "smarter.common.conf.smarter_settings",
                smarter_settings.model_copy(update={"django_secret_key": SecretStr(secret_key)}),
            ),
            patch("logging.config.dictConfig"),
            self.assertLogs("smarter.settings.base.core", level=logging.DEBUG) as captured,
        ):
            os.environ.pop("DJANGO_SECRET_KEY", None)
            namespace = self._reload_preserving("smarter.settings.base.core")
        return namespace, [record.getMessage() for record in captured.records]

    def test_configured_secret_key_is_never_logged(self):
        """A SECRET_KEY from smarter_settings is used as is, and its value never appears in a log message."""
        secret_key = f"unit-test-secret-key-{self.hash_suffix}"
        namespace, messages = self._reload_base_with_secret_key(secret_key)
        self.assertEqual(namespace["SECRET_KEY"], secret_key)
        self.assertFalse([message for message in messages if secret_key in message])

    def test_randomized_secret_key_is_never_logged(self):
        """A missing SECRET_KEY is replaced with a random value, with a warning that does not include it."""
        namespace, messages = self._reload_base_with_secret_key(DEFAULT_MISSING_VALUE)
        secret_key = namespace["SECRET_KEY"]
        self.assertNotEqual(secret_key, DEFAULT_MISSING_VALUE)
        self.assertEqual(len(secret_key), 64)
        self.assertTrue(
            [message for message in messages if message.endswith("SECRET_KEY not set. Using a randomized value.")]
        )
        self.assertFalse([message for message in messages if secret_key in message])

    def test_local_settings_diagnostics(self):
        """Local.py logs its configuration outside of manage.py."""
        with patch.object(sys, "argv", ["uvicorn", "smarter.asgi:application"]):
            namespace = self._reload_preserving("smarter.settings.local")
        self.assertEqual(namespace["environment_name"], "local")


class TestApplicationEntryPoints(SmarterTestBase):
    """Test the ASGI and WSGI applications and the Celery Beat schedule."""

    def setUp(self):
        super().setUp()
        self._django_settings_module = os.environ.get("DJANGO_SETTINGS_MODULE")

    def tearDown(self):
        if self._django_settings_module is not None:
            os.environ["DJANGO_SETTINGS_MODULE"] = self._django_settings_module
        super().tearDown()

    def test_asgi_application(self):
        """Asgi answers the liveness probe, then routes http and websocket traffic."""
        module = fresh_import("smarter.asgi")
        self.assertEqual(type(module.application).__name__, "HealthzASGIMiddleware")
        self.assertIn("http", module.application.app.application_mapping)
        self.assertIn("websocket", module.application.app.application_mapping)
        self.assertEqual(module.__all__, ["application"])

    def test_asgi_runs_the_startup_checks_without_an_event_loop(self):
        """
        Uvicorn imports asgi inside its event loop, where Django refuses to query the database.

        The startup checks run in a thread of their own, which has no event loop, so that check_database can query.
        """
        loops_seen: list[Optional[asyncio.AbstractEventLoop]] = []

        def record_event_loop(checks) -> dict[str, bool]:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            loops_seen.append(loop)
            return {}

        async def import_asgi_in_an_event_loop() -> None:
            fresh_import("smarter.asgi")

        with patch("smarter.apps.core.infrastructure.startup.run_startup_checks", side_effect=record_event_loop):
            asyncio.run(import_asgi_in_an_event_loop())
        self.assertEqual(loops_seen, [None])

    def test_wsgi_application(self):
        """Wsgi wraps the django application with WhiteNoise."""
        module = fresh_import("smarter.wsgi")
        self.assertEqual(type(module.application).__name__, "WhiteNoise")
        self.assertEqual(module.__all__, ["application"])

    def test_celerybeat_schedule(self):
        """Celerybeat routes infrastructure tasks to the infrastructure queue."""
        from smarter.lib.celery_conf import APP

        saved_schedule = APP.conf.beat_schedule
        saved_filename = APP.conf.beat_schedule_filename
        try:
            module = fresh_import("smarter.workers.celerybeat")
            schedule = module.app.conf.beat_schedule
            self.assertIn("aggregate-prompt-history", schedule)
            self.assertEqual(schedule["refresh-llmhost-status"]["options"], module.INFRASTRUCTURE)
            self.assertEqual(schedule["sync-infrastructure-inventory"]["options"], module.INFRASTRUCTURE)
            self.assertEqual(schedule["aggregate-charges"]["options"], module.OPERATIONAL)
            # beat sends a task by its registered name, which a typo would silently break.
            from smarter.apps.frontoffice.llmclient.tasks.delete_orphan_dns_records import (
                delete_orphan_dns_records,
            )

            self.assertEqual(schedule["delete-orphan-dns-records"]["task"], delete_orphan_dns_records.name)
            self.assertEqual(schedule["delete-orphan-dns-records"]["options"], module.INFRASTRUCTURE)
            from smarter.apps.core.journal.tasks.retention import prune_journal_entries

            self.assertEqual(schedule["prune-journal-entries"]["task"], prune_journal_entries.name)
            self.assertEqual(schedule["prune-journal-entries"]["schedule"], timedelta(days=1))
            self.assertEqual(schedule["prune-journal-entries"]["options"], module.OPERATIONAL)
            for entry in schedule.values():
                # the tasks of the Django apps, and of the framework's apps in smarter.lib, e.g. the journal.
                self.assertTrue(entry["task"].startswith(("smarter.apps.", "smarter.lib.")))
        finally:
            APP.conf.beat_schedule = saved_schedule
            APP.conf.beat_schedule_filename = saved_filename


class TestWebSocketConsumers(SmarterTestBase):
    """Test the WebSocket routing."""

    def test_consumers_urlpatterns(self):
        from smarter import consumers

        self.assertIsInstance(consumers.urlpatterns, list)
        self.assertEqual(consumers.__all__, ["urlpatterns"])

    def test_the_terminal_is_routed(self):
        """The terminal's WebSocket is at ws/terminal/.

        Its consumer is tested in the dashboard app.
        """
        from smarter import consumers
        from smarter.apps.backoffice.console.views.terminal_emulator.api.consumers import (
            TerminalConsumer,
        )

        routes = {str(pattern.pattern): pattern.callback for pattern in consumers.urlpatterns}
        self.assertIn("ws/terminal/", routes)
        self.assertIs(routes["ws/terminal/"].consumer_class, TerminalConsumer)
