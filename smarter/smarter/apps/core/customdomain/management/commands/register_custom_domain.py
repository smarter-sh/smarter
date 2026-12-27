"""
The ``register_custom_domain`` command: an administrator registers a domain on behalf of the account that owns it.

An organization normally registers its domain itself, with ``smarter deploy``. The work then happens in a Celery
worker, and an error appears only in the worker's log. This command does the same work in the foreground, for an
administrator who helps an organization, or who has to find out why a registration fails. It ends by showing the name
servers, which the organization needs in order to delegate the domain.

Usage::

    python manage.py register_custom_domain <account_number> <domain>

**How it works**

For example, a user has applied a CustomDomain manifest for ``example.com``, and asks for help:

1. The administrator runs the command with the user's account number and ``example.com``.
2. The command checks that the CustomDomain exists, and belongs to that account.
3. It calls :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` directly,
   which creates the domain's DNS zone, stores the zone's id, and queues the domain's verification.
4. It logs the zone's name servers. The organization adds them as NS records at its registrar, and Smarter, which
   checks periodically, then finds the delegation.

**Limits**

- The command doesn't create the CustomDomain. Apply its manifest first.
- A new DNS zone is a billable cloud resource. Running the command again for the same domain creates no second one.
- If the cloud services are unavailable, or the account has no such CustomDomain, the command prints the reason and
  exits with status 1.
"""

from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tasks.register_custom_domain import (
    register_custom_domain,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Registers a custom domain for a customer's account, and reports the name servers of its DNS zone.

    The account must already have a CustomDomain with the domain name, e.g. from ``smarter apply``. The command:

    1. checks that the cloud services are available, and that the CustomDomain exists and belongs to the account;
    2. runs :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` synchronously,
       which creates the DNS zone, e.g. in AWS Route53, and queues the domain's verification;
    3. reports the name servers, which the customer adds as NS records to the DNS settings of the root domain.

    **Parameters**

    - ``account_number``: the number of the Smarter account. Required.
    - ``domain``: the domain name, e.g. ``example.com``. Required.
    """

    def add_arguments(self, parser):
        """
        Add the ``account_number`` and ``domain`` arguments, both of which are required.

        :param parser: The command's argument parser.
        """
        parser.add_argument("account_number", type=str, help="The Smarter account number.")
        parser.add_argument("domain", type=str, help="The domain name to register.")

    def handle(self, *args, **options):
        """
        Register the domain, and log the name servers to which the customer must delegate it.

        **Side effects:** creates a DNS zone, which may be billable, and queues the domain's verification.

        :param args: Positional arguments (unused).
        :param options: The parsed options: ``account_number`` and ``domain``.
        :raises Account.DoesNotExist: If no account has the account number.
        :raises CommandError: If the cloud services are unavailable, the CustomDomain does not exist or belongs to
            another account, or the registration does nothing. ``manage.py`` prints the message, and exits with status
            1.
        """
        self.handle_begin()

        if not infrastructure.ready:
            raise CommandError("Cloud services are currently unavailable. Please try again later.")

        account_number = options["account_number"]
        domain = options["domain"]

        account = Account.objects.get(account_number=account_number)

        # an account may have several CustomDomains of the same domain, e.g. one and its clone.
        custom_domains = CustomDomain.objects.filter(domain_name=domain)
        if not custom_domains.exists():
            raise CommandError(f"The domain name {domain} does not exist.")
        own_custom_domains = custom_domains.filter(user_profile__account=account)
        if not own_custom_domains.exists():
            raise CommandError(f"The domain name {domain} is already registered by another account.")

        # False: the infrastructure services are not available, so nothing was registered.
        registered = register_custom_domain(account_id=account.id, domain_name=domain)
        if registered is False:
            raise CommandError(
                f"Failed to register the domain name {domain} for account {account.account_number} {account.company_name}."
            )

        custom_domain = own_custom_domains.exclude(aws_hosted_zone_id="").first()
        if custom_domain is None:
            raise CommandError(f"The domain name {domain} was registered, but has no DNS zone.")
        ns_records = infrastructure.dns.get_name_servers(custom_domain.aws_hosted_zone_id)
        self.handle_completed_success(
            msg=f"Successfully registered the domain name {domain} for account {custom_domain.user_profile.cached_account.account_number} {custom_domain.user_profile.cached_account.company_name}. Please begin the domain verification process once you've added these NS records to the root domain's DNS settings: {ns_records}"
        )
