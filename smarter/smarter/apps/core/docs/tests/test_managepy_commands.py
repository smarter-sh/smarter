"""Test the ``generate_example_manifests`` management command."""

import os
from io import StringIO

import yaml
from django.core.management import call_command

from smarter.lib.unittest.base_classes import SmarterTestBase

OUTPUT_FOLDER = "/home/smarter_user/data/manifests/example_manifests"


class TestGenerateExampleManifests(SmarterTestBase):
    """
    Test that ``generate_example_manifests`` writes example manifests as YAML files.

    The command gives a person or a program the complete set of examples on disk, the same ones that the CLI's API
    returns. The test runs the real command, which writes to :data:`OUTPUT_FOLDER` in the container, and then reads
    every YAML file in the folder. It doesn't compare the files with the list of kinds, or delete them afterwards, so
    files of an earlier run are read too.
    """

    def test_generate_example_manifests(self):
        """The folder has YAML files after the command runs, and each manifest in them names its kind."""
        call_command("generate_example_manifests", stdout=StringIO(), stderr=StringIO())
        files = [name for name in os.listdir(OUTPUT_FOLDER) if name.endswith((".yaml", ".yml"))]
        self.assertTrue(files)
        for name in files:
            with self.subTest(file=name), open(os.path.join(OUTPUT_FOLDER, name), encoding="utf-8") as f:
                manifest = yaml.safe_load(f)
                if isinstance(manifest, dict):
                    self.assertIn("kind", manifest)
