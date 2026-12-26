"""Test the settings diagnostics that every environment logs: :mod:`smarter.settings.utils.utils`."""

from typing import Optional
from unittest.mock import MagicMock, patch

from smarter.common.conf.settings import Settings
from smarter.common.const import SmarterKubernetesPodKinds, SmarterPodCapabilities
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.settings.utils.utils import (
    log_container_diagnostics,
    log_smtp_configuration,
)

MODULE = "smarter.settings.utils.utils"

SMTP_SETTINGS = {
    "SMTP_HOST": "smtp.example.com",
    "SMTP_PORT": 587,
    "SMTP_USE_SSL": False,
    "SMTP_USE_TLS": True,
}
"""An environment's SMTP settings, with a placeholder host."""


class TestLogSmtpConfiguration(SmarterTestBase):
    """The SMTP diagnostics warn only when a process that sends email has no SMTP server."""

    def patch_settings(
        self,
        smtp_is_configured: bool,
        service_type: Optional[str],
        database_unavailable: bool = False,
        email_backend: str = "smtp",
    ) -> None:
        """
        Log with the settings of a pod of this kind, with or without an SMTP server.

        A real Settings would ask AWS STS when it starts, so the settings are a stand-in, whose
        sends_email and pod_description() are the real Settings code, run on the stand-in.
        """
        settings = MagicMock(
            smtp_is_configured=smtp_is_configured,
            email_is_configured=smtp_is_configured,
            subsystem_email_backend=email_backend,
            aws_region="ca-central-1",
            service_type=service_type,
            database_unavailable=database_unavailable,
        )
        settings.sends_email = Settings.sends_email.fget(settings)  # type: ignore[attr-defined]
        settings.pod_description.side_effect = lambda: Settings.pod_description(settings)
        settings_patcher = patch(f"{MODULE}.smarter_settings", settings)
        settings_patcher.start()
        self.addCleanup(settings_patcher.stop)

    def test_a_configured_server_is_logged_at_debug(self):
        """A configured server is logged, with its host and port, and nothing warns."""
        self.patch_settings(smtp_is_configured=True, service_type=SmarterKubernetesPodKinds.API)
        with self.assertLogs(MODULE, level="DEBUG") as logs:
            log_smtp_configuration(SMTP_SETTINGS)
        self.assertEqual([record.levelname for record in logs.records], ["DEBUG"])
        self.assertIn("smtp.example.com:587", logs.output[0])

    def test_a_missing_server_warns_where_email_is_sent(self):
        """Each kind of pod that sends email, and a process of no known kind, warns when it has no SMTP server."""
        kinds: list[Optional[str]] = list(SmarterPodCapabilities.email)
        kinds.append(None)
        for kind in kinds:
            with self.subTest(kind=kind):
                self.patch_settings(smtp_is_configured=False, service_type=kind)
                with self.assertLogs(MODULE, level="DEBUG") as logs:
                    log_smtp_configuration(SMTP_SETTINGS)
                self.assertEqual([record.levelname for record in logs.records], ["WARNING"])
                self.assertIn("SMTP server not configured", logs.output[0])

    def test_pods_that_send_no_email_confirm_that_smtp_is_disabled(self):
        """Celery Beat and the other kinds that send no email have no SMTP server by design (#1117): INFO, no warning."""
        for kind in (
            SmarterKubernetesPodKinds.BEAT,
            SmarterKubernetesPodKinds.JOB_MIGRATE,
            SmarterKubernetesPodKinds.BASTION,
        ):
            with self.subTest(kind=kind):
                self.patch_settings(smtp_is_configured=False, service_type=kind)
                with self.assertLogs(MODULE, level="DEBUG") as logs:
                    log_smtp_configuration(SMTP_SETTINGS)
                self.assertEqual([record.levelname for record in logs.records], ["INFO"])
                label = SmarterKubernetesPodKinds.labels[kind]
                self.assertIn(f"SMTP is disabled for {label}, by design", logs.output[0])

    def test_the_restricted_workers_confirm_that_smtp_is_disabled(self):
        """The tool worker and the Extension worker have no SMTP server by design (ADR-038, #1069): INFO, no warning."""
        for kind in SmarterKubernetesPodKinds.restricted:
            with self.subTest(kind=kind):
                self.patch_settings(smtp_is_configured=False, service_type=kind, database_unavailable=True)
                with self.assertLogs(MODULE, level="DEBUG") as logs:
                    log_smtp_configuration(SMTP_SETTINGS)
                self.assertEqual([record.levelname for record in logs.records], ["INFO"])
                label = SmarterKubernetesPodKinds.labels[kind]
                self.assertIn(f"SMTP is disabled for {label}, by design", logs.output[0])

    def test_ses_is_logged_at_debug(self):
        """With the ses backend there is no SMTP server: the SES region is logged, and nothing warns (#1085)."""
        self.patch_settings(smtp_is_configured=True, service_type=SmarterKubernetesPodKinds.API, email_backend="ses")
        with self.assertLogs(MODULE, level="DEBUG") as logs:
            log_smtp_configuration(SMTP_SETTINGS)
        self.assertEqual([record.levelname for record in logs.records], ["DEBUG"])
        self.assertIn("AWS SES, in ca-central-1", logs.output[0])

    def test_unconfigured_ses_warns_only_where_email_is_sent(self):
        """With the ses backend, a pod that sends email warns without a From address or region; Beat logs nothing."""
        self.patch_settings(smtp_is_configured=False, service_type=SmarterKubernetesPodKinds.API, email_backend="ses")
        with self.assertLogs(MODULE, level="DEBUG") as logs:
            log_smtp_configuration(SMTP_SETTINGS)
        self.assertEqual([record.levelname for record in logs.records], ["WARNING"])
        self.assertIn("AWS SES email needs a From address", logs.output[0])
        self.patch_settings(smtp_is_configured=False, service_type=SmarterKubernetesPodKinds.BEAT, email_backend="ses")
        with self.assertNoLogs(MODULE, level="DEBUG"):
            log_smtp_configuration(SMTP_SETTINGS)


class TestLogContainerDiagnostics(SmarterTestBase):
    """
    Test that the container's diagnostics are logged on Linux, and skipped on other operating systems.

    The files that they read exist only on Linux. The tests replace the name of the operating system, and the function
    that opens the files, so they have the same result wherever they run.
    """

    def log_levels(self, platform: str) -> tuple[list[str], str]:
        """
        Log the diagnostics on an operating system where none of the files exists.

        :param platform: The operating system, as in ``sys.platform``.
        :returns: The level of each log entry, and the text of all of them.
        """
        with (
            patch(f"{MODULE}.sys.platform", platform),
            patch(f"{MODULE}.open", create=True, side_effect=FileNotFoundError),
            patch(f"{MODULE}.log_resource_limits") as log_resource_limits,
            self.assertLogs(MODULE, level="DEBUG") as logs,
        ):
            log_container_diagnostics()
        self.assertEqual(log_resource_limits.called, platform == "linux")
        levels = [record.levelname for record in logs.records]
        return levels, "\n".join(logs.output)

    def test_a_mac_skips_them_without_a_warning(self):
        """On macOS, one DEBUG entry says that they are skipped."""
        levels, output = self.log_levels("darwin")
        self.assertEqual(levels, ["DEBUG"])
        self.assertIn("on darwin", output)

    def test_a_missing_file_warns_on_linux(self):
        """On Linux, each missing file is a warning, and none is an error."""
        levels, output = self.log_levels("linux")
        self.assertEqual(levels, ["WARNING", "WARNING"])
        self.assertIn("Container uptime not available", output)
        self.assertIn("Debian version file not found", output)
