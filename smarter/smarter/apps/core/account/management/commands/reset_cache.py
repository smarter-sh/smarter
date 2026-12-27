"""
The ``reset_cache`` command: deletes every entry of Django's default cache.

Smarter caches objects such as accounts and user profiles. An operator runs this command when cached data is suspected
to be out of date, for example after changing rows directly in the database. The platform refills the cache as it is
used, so requests may be slower for a short time.

**Command line**

::

    python manage.py reset_cache

The command has no options of its own. It clears the whole cache, not only the entries of accounts.
"""

from django.core.cache import cache
from django.core.management.base import CommandError

from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Implements ``manage.py reset_cache``, which clears Django's default cache.

    :meth:`handle` calls ``cache.clear()``. If the cache is unavailable, the command fails with a one-line error message
    and exit status 1, so that a script that runs it can detect the failure.
    """

    def handle(self, *args, **options):
        """
        Clear the cache.

        :param args: Unused.
        :param options: The parsed command-line options, which are unused.
        :raises CommandError: If the cache could not be cleared.
        """
        self.handle_begin()

        # Add logic to reset the Django cache here
        try:
            cache.clear()  # Clear the cache
        # pylint: disable=broad-except
        except Exception as e:
            raise CommandError(f"Could not clear the cache: {e}") from e

        self.handle_completed_success(msg="reset_cache command completed successfully.")
