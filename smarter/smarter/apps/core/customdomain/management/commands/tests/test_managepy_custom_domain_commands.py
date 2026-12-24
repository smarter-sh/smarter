"""
Test manage.py register_custom_domain and verify_custom_domain.

Registering and verifying a domain changes real DNS, so the Celery tasks and
the infrastructure services are mocked in each command's module.
"""

from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)

COMMANDS = "smarter.apps.core.customdomain.management.commands"


class TestCustomDomainCommands(TestAccountMixin, TestCustomDomainQueuedTasksMixin):
    """Test manage.py register_custom_domain and verify_custom_domain."""

    def run_command(self, command_name: str, *args, **options) -> str:
        out = StringIO()
        call_command(command_name, *args, stdout=out, stderr=out, **options)
        return out.getvalue()

    def setUp(self):
        super().setUp()
        infrastructure_patcher = patch(f"{COMMANDS}.register_custom_domain.infrastructure")
        self.infrastructure = infrastructure_patcher.start()
        self.addCleanup(infrastructure_patcher.stop)
        register_patcher = patch(f"{COMMANDS}.register_custom_domain.register_custom_domain")
        self.register_custom_domain = register_patcher.start()
        self.addCleanup(register_patcher.stop)
        # the task that the command runs in the foreground. TestCustomDomainQueuedTasksMixin records the one it queues.
        verify_patcher = patch(f"{COMMANDS}.verify_custom_domain.verify_custom_domain")
        self.verify_in_foreground = verify_patcher.start()
        self.addCleanup(verify_patcher.stop)
        self.verify_queued = self.customdomain_tasks["verify_custom_domain"].apply_async
        self.domain = f"test-{self.hash_suffix}.example.com".lower()

    def test_register_when_the_cloud_is_unavailable(self):
        self.infrastructure.ready = False
        self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.register_custom_domain.assert_not_called()

    def test_register_unknown_domain(self):
        self.infrastructure.ready = True
        self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.register_custom_domain.assert_not_called()

    def create_custom_domain(self) -> CustomDomain:
        custom_domain = CustomDomain.objects.create(
            user_profile=self.user_profile, domain_name=self.domain, aws_hosted_zone_id="ZTESTCOMMANDS"
        )
        self.addCleanup(CustomDomain.objects.filter(pk=custom_domain.pk).delete)
        return custom_domain

    def test_register(self):
        self.create_custom_domain()
        self.infrastructure.ready = True
        self.register_custom_domain.return_value = True
        self.infrastructure.dns.get_name_servers.return_value = ["ns-1.awsdns.com"]
        self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.register_custom_domain.assert_called_once_with(account_id=self.account.id, domain_name=self.domain)
        self.infrastructure.dns.get_name_servers.assert_called_once_with("ZTESTCOMMANDS")

    def test_register_failure(self):
        self.create_custom_domain()
        self.infrastructure.ready = True
        self.register_custom_domain.return_value = False
        self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.infrastructure.dns.get_name_servers.assert_not_called()

    def test_verify_in_foreground(self):
        self.create_custom_domain()
        with patch(f"{COMMANDS}.verify_custom_domain.infrastructure") as infrastructure:
            self.run_command("verify_custom_domain", self.domain, foreground=True)
        self.verify_in_foreground.assert_called_once_with(
            hosted_zone_id="ZTESTCOMMANDS", sleep_interval=1800, max_attempts=48
        )
        self.verify_queued.assert_not_called()
        infrastructure.dns.get_name_servers.assert_called_once_with("ZTESTCOMMANDS")

    def test_verify_as_celery_task(self):
        self.create_custom_domain()
        with patch(f"{COMMANDS}.verify_custom_domain.infrastructure"):
            self.run_command("verify_custom_domain", self.domain)
        expected = {
            "hosted_zone_id": "ZTESTCOMMANDS",
            "sleep_interval": 1800,
            "max_attempts": 48,
            "attempt": 0,
            "task_id": None,
        }
        self.verify_queued.assert_called_once_with(kwargs=expected, countdown=0)
        self.verify_in_foreground.assert_not_called()

    def test_verify_unknown_domain(self):
        with patch(f"{COMMANDS}.verify_custom_domain.infrastructure", MagicMock()):
            with self.assertRaises(SystemExit):
                self.run_command("verify_custom_domain", self.domain)
        self.verify_in_foreground.assert_not_called()
        self.verify_queued.assert_not_called()
        self.assertFalse(CustomDomain.objects.filter(domain_name=self.domain).exists())
