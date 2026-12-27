"""Test the icons of the SAM kinds, and the source of the platform's SAMKinds."""

import re
from pathlib import Path

from smarter.apps.core.platform.sam.kinds import (
    SAM_KIND_ICON_DEFAULT,
    SAM_KIND_ICONS,
    SAMKinds,
    current_kind,
    names_of_kind,
    sam_kind_icon,
)
from smarter.common.const import PYTHON_ROOT
from smarter.lib.unittest.base_classes import SmarterTestBase

KEEN_ICONS_CSS = Path(PYTHON_ROOT) / "smarter" / "static" / "assets" / "plugins" / "global" / "plugins.bundle.css"
"""The web console's global stylesheet, which defines the Keen Icons."""


class TestSAMKindsIcon(SmarterTestBase):
    """
    Test that each SAM kind has an icon of its own that the web console can display.

    ``sam_kind_icon()`` accepts a member or its value, in any case, and returns the default for any other kind. An icon
    that the console's stylesheet doesn't define would be blank, so the tests search the stylesheet for each.
    """

    def test_every_kind_has_an_icon_of_its_own(self):
        """Every SAM kind has an icon, and no two kinds share one, except a deprecated kind and its replacement."""
        self.assertEqual(set(SAM_KIND_ICONS), set(SAMKinds.all()))
        icons = []
        for kind in SAMKinds:
            if kind.deprecation is None:
                icons.append(sam_kind_icon(kind))
            else:
                self.assertEqual(sam_kind_icon(kind), sam_kind_icon(kind.deprecation.replaced_by))
        self.assertEqual(len(icons), len(set(icons)), icons)
        self.assertNotIn(SAM_KIND_ICON_DEFAULT, icons)

    def test_icon(self):
        """A kind is a member or its value, in any case; any other kind has the default icon."""
        self.assertEqual(sam_kind_icon(SAMKinds.SECRET), "lock-2")
        self.assertEqual(sam_kind_icon("Secret"), "lock-2")
        self.assertEqual(sam_kind_icon("sqlplugin"), sam_kind_icon(SAMKinds.SQL_PLUGIN))
        self.assertEqual(sam_kind_icon("Extension"), SAM_KIND_ICON_DEFAULT)

    def test_icons_are_keen_icons(self):
        """Every icon, and the default, is defined by the web console's stylesheet."""
        if not KEEN_ICONS_CSS.exists():
            self.skipTest(f"{KEEN_ICONS_CSS} is not here.")
        defined = set(re.findall(r"\.ki-([a-z0-9-]+)", KEEN_ICONS_CSS.read_text(encoding="utf-8", errors="ignore")))
        for icon in [*SAM_KIND_ICONS.values(), SAM_KIND_ICON_DEFAULT]:
            self.assertIn(icon, defined, f"ki-{icon} is not a Keen icon")


class TestDeprecatedKinds(SmarterTestBase):
    """Test how the platform treats a deprecated kind and the kind that replaces it as one."""

    def test_current_kind(self):
        """A deprecated kind has the name of its replacement, and any other value is returned as it is."""
        self.assertEqual(current_kind("Plugin"), "StaticPlugin")
        self.assertEqual(current_kind("SmarterAuthToken"), "AuthToken")
        for kind in ("StaticPlugin", "Secret", "Extension", ""):
            self.assertEqual(current_kind(kind), kind)

    def test_names_of_kind(self):
        """The names are the current one first, whichever name was given."""
        self.assertEqual(names_of_kind("Plugin"), ("StaticPlugin", "Plugin"))
        self.assertEqual(names_of_kind("AuthToken"), ("AuthToken", "SmarterAuthToken"))
        self.assertEqual(names_of_kind("Secret"), ("Secret",))


class TestSAMKindsSource(SmarterTestBase):
    """
    Test that the platform uses the SAMKinds of smarter-types, rather than define its own.

    The Smarter Python SDK shares that class. Its values and apply order are tested in smarter-types.
    """

    def test_samkinds_is_from_smarter_types(self):
        """The platform re-exports smarter-types' SAMKinds, rather than defining its own."""
        import smarter_types  # pylint: disable=import-outside-toplevel

        self.assertIs(SAMKinds, smarter_types.SAMKinds)
