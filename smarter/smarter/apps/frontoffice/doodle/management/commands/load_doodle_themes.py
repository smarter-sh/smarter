"""The ``load_doodle_themes`` command, which loads the doodles' theme catalog into the database."""

from pydantic import ValidationError

from smarter.apps.frontoffice.doodle.const import THEMES_PATH
from smarter.apps.frontoffice.doodle.themes import load_themes
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Load the theme catalog into the database, and draw each theme's artwork on the current base scene.

    ``initialize_platform`` runs it. The catalog is ``smarter/apps/frontoffice/doodle/data/themes/``.
    """

    help = "Load the doodle theme catalog, and compose each theme's artwork."

    def add_arguments(self, parser):
        """
        Add the ``--folder`` option.

        :param parser: The command's parser.
        """
        parser.add_argument("--folder", type=str, default=THEMES_PATH, help="The catalog's folder.")

    def handle(self, *args, **options):
        """
        Load the catalog, and say how many themes it has.

        The command exits with an error if a theme's file or its props aren't valid. No theme is changed then.

        :param args: Unused.
        :param options: The command's options.
        """
        self.handle_begin()
        folder = options["folder"]
        try:
            themes = load_themes(folder)
        except (ValidationError, SmarterValueError, ValueError, OSError) as e:
            self.handle_completed_failure(e, f"Failed to load the doodle themes from {folder}.")
            return
        self.stdout.write(self.style.SUCCESS(f"Loaded {len(themes)} doodle themes."))
        self.handle_completed_success()
