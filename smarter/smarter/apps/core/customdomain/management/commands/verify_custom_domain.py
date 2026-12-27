"""
The ``verify_custom_domain`` command: an administrator restarts the verification of a custom domain.

Smarter starts to verify a domain when it is registered, and by default gives up after 24 hours. An organization may
need longer than that, for example because another department manages its registrar. Its domain is then Failed, and
stays so even after the NS records are correct, because nothing checks them anymore. This command makes Smarter check
again. The owner of the domain can do the same with ``smarter deploy``.

Usage::

    python manage.py verify_custom_domain <domain> [--foreground]

**How it works**

For example, ``example.com`` failed yesterday, and its owner has now added the NS records:

1. The administrator runs ``manage.py verify_custom_domain example.com``.
2. The command queues :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`, and
   logs the name servers that the domain must be delegated to, so that the administrator can compare them.
3. The task checks the domain immediately, and then every 30 minutes, up to 48 times in all.
4. Once the domain is delegated and its certificate issuer is Ready, the domain is Verified, and the resources that
   use it are deployed on it.

**Limits**

- The command reports that verification has started, not its result. Read the result in ``smarter describe``, or in
  the web console's Custom Domain list.
- With ``--foreground``, the first check runs in the command's own process, which shows its log. The command then
  reports whether the domain is verified or will be checked again, and exits with status 1 if it can't be verified.
- A domain that was never registered has no DNS zone, and cannot be verified, so the command exits with status 1.
  Register it first.
"""

from django.core.management.base import CommandError

from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tasks.queue import queue_verify_custom_domain
from smarter.apps.core.customdomain.tasks.verify_custom_domain import (
    verify_custom_domain,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Starts the verification of a registered custom domain, in the background or in the foreground.

    By default, the command queues
    :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`, and reports the name
    servers to which the customer must delegate the domain. The task checks the domain every 30 minutes, up to 48
    times.

    **Parameters**

    - ``domain``: the domain name, e.g. ``example.com``. Required.
    - ``--foreground``: make the first check in this process. If the domain is not verified yet, the further checks
      are queued as Celery tasks, and the command reports which of the two is the case.
    """

    def add_arguments(self, parser):
        """
        Add the ``domain`` argument, and the ``--foreground`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument("domain", type=str, help="The domain name to register.")
        parser.add_argument("--foreground", action="store_true", help="Run the task in the foreground")

    def handle(self, *args, **options):
        """
        Queue the verification of the domain, or run its first check in the foreground.

        :param args: Positional arguments (unused).
        :param options: The parsed options: ``domain`` and ``foreground``.
        :raises CommandError: If no account has a CustomDomain with the domain name, if it has no DNS zone, or if the
            check in the foreground fails. ``manage.py`` prints the message, and exits with status 1.
        """
        self.handle_begin()

        domain = options["domain"]
        foreground = options["foreground"]

        # several CustomDomains may have the same domain, e.g. one and its clone. Only a registered one has a DNS zone.
        custom_domains = CustomDomain.objects.filter(domain_name=domain)
        if not custom_domains.exists():
            raise CommandError(f"The domain name {domain} is not registered with any Smarter account.")
        custom_domain = custom_domains.exclude(aws_hosted_zone_id="").first()
        if custom_domain is None:
            raise CommandError(f"The domain name {domain} has no DNS zone. Run register_custom_domain first.")

        if foreground:
            print(f"Verifying {domain}")
            verified = verify_custom_domain(
                hosted_zone_id=custom_domain.aws_hosted_zone_id, sleep_interval=1800, max_attempts=48
            )
            if verified is None:
                # the check has saved the step that is incomplete.
                custom_domain.refresh_from_db()
                self.handle_completed_success(
                    msg=f"{domain} is not verified yet, and will be checked again: {custom_domain.verification_message}"
                )
                return
            if not verified:
                raise CommandError(f"{domain} could not be verified. See the log for the reason.")
            self.handle_completed_success(
                msg=f"Successfully verified the domain name {domain} for account {custom_domain.user_profile.account.account_number} {custom_domain.user_profile.account.company_name}."
            )
        else:
            print(f"Verifying {domain} as a Celery task.")
            queue_verify_custom_domain(custom_domain.aws_hosted_zone_id, sleep_interval=1800, max_attempts=48)
            ns_records = infrastructure.dns.get_name_servers(custom_domain.aws_hosted_zone_id)

            self.handle_completed_success(
                msg=f"Smarter has initiated the domain verification process for the domain name {domain} for account {custom_domain.user_profile.account.account_number} {custom_domain.user_profile.account.company_name}. This process may take up to 24 hours to complete. Please ensure that the root domain DNS settings include the following NS records: {ns_records}"
            )
