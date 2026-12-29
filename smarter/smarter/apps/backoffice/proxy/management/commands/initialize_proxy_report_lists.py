"""The ``initialize_proxy_report_lists`` command, which creates the first Proxy report distribution list."""

from django.core.exceptions import ValidationError

from smarter.apps.backoffice.proxy.models.report_distribution_list import (
    seed_admin_distribution_list,
)
from smarter.common.conf import smarter_settings
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Create the platform's first Proxy report distribution list, ``smarter-admin``.

    It sends the whole platform's month-end Proxy usage report to the platform's admin,
    ``smarter_settings.platform_email_admin``. The list is created only while there are no lists at all, so a list that
    a superuser changed or deleted stays as they left it. ``initialize_platform`` runs the command.
    """

    help = "Create the platform admin's Proxy report distribution list, if there are no lists yet."

    def handle(self, *args, **options):
        """
        Create the list, if there are no lists yet.

        :param args: Unused.
        :param options: The command's options, unused.
        """
        self.handle_begin()
        admin_email = str(smarter_settings.platform_email_admin)
        try:
            distribution_list = seed_admin_distribution_list(admin_email)
        except ValidationError as e:
            self.handle_completed_failure(e, "The platform's admin email address is not valid.")
            return
        if distribution_list is None:
            self.stdout.write("There already are Proxy report distribution lists. None was created.")
        else:
            self.stdout.write(
                self.style.SUCCESS(f"Created the Proxy report distribution list {distribution_list.name}.")
            )
        self.handle_completed_success()
