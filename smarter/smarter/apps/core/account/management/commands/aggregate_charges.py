"""
The ``aggregate_charges`` command: adds the open charges up into hourly totals immediately.

Smarter records a charge for each LLM call. :func:`~smarter.apps.core.account.models.charge.aggregate_charges` adds them
up by resource and hour into :class:`~smarter.apps.core.account.models.AggregatedCharges`, which keeps the table of
charges small. It then deletes the charges, except those that belong to a journaled request, which the usage reports
still need. It also combines the hours of previous months into days.

Celery Beat runs the same function every hour. An operator needs this command only to run it at another time, for
example while Celery Beat is stopped.

**Command line**

::

    python manage.py aggregate_charges

The command has no options of its own, and prints the number of charges that it aggregated.
"""

from smarter.apps.core.account.models.charge import aggregate_charges
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py aggregate_charges``, which aggregates the open charges.

    :meth:`handle` runs the aggregation in the command's own process, not in a Celery worker, so the work is complete
    when the command ends. Running the command again is harmless: it aggregates only the charges that were created
    since.
    """

    def handle(self, *args, **options):
        """
        Aggregate the open charges, and print their number.

        :param args: Unused.
        :param options: The parsed command-line options, which are unused.
        """
        self.handle_begin()

        num_aggregated = aggregate_charges()
        self.handle_completed_success(msg=f"Aggregated {num_aggregated} charges.")
