"""
Test the ``register_custom_domain`` and ``verify_custom_domain`` management commands.

Registering and verifying a domain changes real DNS, so the Celery tasks and the infrastructure services are mocked in
each command's module.
"""

from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)

COMMANDS = "smarter.apps.core.customdomain.management.commands"


class TestCustomDomainCommands(TestAccountMixin, TestCustomDomainQueuedTasksMixin):
    """
    Test what ``register_custom_domain`` and ``verify_custom_domain`` do with a domain, and with one they can't find.

    An administrator runs these commands on behalf of an account. ``register_custom_domain`` creates the domain's DNS
    zone, and then reads the zone's name servers, to which the owner must delegate the domain. If the domain is unknown,
    or the cloud is unavailable, it registers nothing. ``verify_custom_domain`` queues a Celery task, or runs the first
    check in the foreground if the option is given, and exits with an error if the domain is unknown.

    :meth:`setUp` replaces the tasks that the commands run directly, and the infrastructure services, with mocks,
    because the real ones change DNS. The queued tasks are recorded, not sent. The tests check which of these a command
    calls, not what it prints.
    """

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
        with self.assertRaises(CommandError):
            self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.register_custom_domain.assert_not_called()

    def test_register_unknown_domain(self):
        self.infrastructure.ready = True
        with self.assertRaises(CommandError):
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
        with self.assertRaises(CommandError):
            self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.infrastructure.dns.get_name_servers.assert_not_called()

    def test_register_and_verify_a_domain_with_a_clone(self):
        """Both commands accept a domain of which the account has several CustomDomains."""
        clone = self.create_custom_domain().clone(new_name=f"clone_{self.hash_suffix}")
        self.addCleanup(CustomDomain.objects.filter(pk=clone.pk).delete)
        self.infrastructure.ready = True
        self.register_custom_domain.return_value = True
        self.run_command("register_custom_domain", self.account.account_number, self.domain)
        self.register_custom_domain.assert_called_once()
        with patch(f"{COMMANDS}.verify_custom_domain.infrastructure"):
            self.run_command("verify_custom_domain", self.domain)
        self.verify_queued.assert_called_once()

    def test_verify_in_foreground(self):
        """The command succeeds if the domain is verified or will be checked again, and fails otherwise."""
        self.create_custom_domain()
        self.verify_in_foreground.return_value = None
        self.run_command("verify_custom_domain", self.domain, foreground=True)
        self.verify_in_foreground.return_value = False
        with self.assertRaises(CommandError):
            self.run_command("verify_custom_domain", self.domain, foreground=True)
        self.verify_in_foreground.reset_mock()
        self.verify_in_foreground.return_value = True
        self.run_command("verify_custom_domain", self.domain, foreground=True)
        self.verify_in_foreground.assert_called_once_with(
            hosted_zone_id="ZTESTCOMMANDS", sleep_interval=1800, max_attempts=48
        )
        self.verify_queued.assert_not_called()

    def test_verify_an_unregistered_domain(self):
        """A CustomDomain without a DNS zone can't be verified."""
        custom_domain = self.create_custom_domain()
        CustomDomain.objects.filter(pk=custom_domain.pk).update(aws_hosted_zone_id="")
        with self.assertRaises(CommandError):
            self.run_command("verify_custom_domain", self.domain)
        self.verify_queued.assert_not_called()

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
            with self.assertRaises(CommandError):
                self.run_command("verify_custom_domain", self.domain)
        self.verify_in_foreground.assert_not_called()
        self.verify_queued.assert_not_called()
        self.assertFalse(CustomDomain.objects.filter(domain_name=self.domain).exists())
