"""Test the generation of a project's repository, with a small template in place of smarter-cookiecutter."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.frontoffice.appbuilder import repositories
from smarter.apps.frontoffice.appbuilder.assistant.context import ProjectContext
from smarter.apps.frontoffice.appbuilder.const import ARCHITECTURE_PATH, DESIGN_PATH
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.tasks import repositories as tasks
from smarter.lib import json

from .base_classes import TestAppProjectBase

QUESTIONS = {
    "project_name": "Acme",
    "project_slug": "acme",
    "repository_name": "acme",
    "resource_prefix": "acme",
    "organization_name": "Acme Corp",
    "project_description": "An app.",
}


SKILL = """---
name: {{ cookiecutter.project_slug }}-development
description: Start here for any change to the {{ cookiecutter.project_name }} repository.
---
"""
"""The project's own skill, whose header is written as smarter-cookiecutter's is."""


def write_template(root: Path) -> None:
    """Write a template that has a file of each kind that matters here."""
    repository = root / "{{cookiecutter.repository_name}}"
    files = {
        root / "cookiecutter.json": json.dumps(QUESTIONS),
        root
        / "hooks"
        / "post_gen_project.py": ('import os\nos.makedirs(".claude")\nos.symlink("../skills", ".claude/skills")\n'),
        repository / "CLAUDE.md": "# {{ cookiecutter.project_name }}: {{ cookiecutter.project_description }}",
        repository / DESIGN_PATH: "# {{ cookiecutter.project_name }}",
        repository / "skills" / "{{cookiecutter.project_slug}}-development" / "SKILL.md": SKILL,
        repository / "src" / "core" / ".gitkeep": "",
    }
    for filespec, content in files.items():
        filespec.parent.mkdir(parents=True, exist_ok=True)
        filespec.write_text(content, encoding="utf-8")


class TestRepositories(TestAppProjectBase):
    """
    Test which files are generated for a project, and which are kept when they are generated again.

    Renaming an app generates its files again, and the user's work must survive that. A file that was changed keeps its
    text, App Builder continues to follow the template's version of ``CLAUDE.md`` and the skills, and an app with a
    manifest is left as it is. Cookiecutter evaluates its input as Jinja templates, so the tests also prove that an
    app's name and description are never executed.

    :meth:`setUpClass` replaces smarter-cookiecutter with a small template from :func:`write_template`, in a temporary
    folder. Cookiecutter itself runs for real. :meth:`paths` returns the project's files.
    """

    folder: tempfile.TemporaryDirectory

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        write_template(Path(cls.folder.name))
        patcher = patch.object(repositories, "smarter_settings")
        settings = patcher.start()
        cls.addClassCleanup(patcher.stop)
        settings.app_appbuilder_template = cls.folder.name
        settings.app_appbuilder_template_version = "v1.1.0"

    def paths(self, project: AppProject) -> dict[str, str]:
        """The project's files, by path."""
        return dict(AppFile.objects.filter(project=project).values_list("path", "content"))

    def test_generate_rename_and_settle(self):
        """A new name changes the files, but not one that App Builder changed, until there is a manifest."""
        project = self.new_project("Clinic assistant")
        self.app_builder_tasks["generate_app_repository"].delay.assert_called_once_with(project.pk)
        self.assertTrue(tasks.generate_app_repository(project.pk))
        files = self.paths(project)
        expected = [
            "CLAUDE.md",
            ARCHITECTURE_PATH,
            DESIGN_PATH,
            "skills/clinic-assistant-development/SKILL.md",
            "src/core/.gitkeep",
        ]
        self.assertEqual(sorted(files), sorted(expected))
        self.assertTrue(files["CLAUDE.md"].startswith("# Clinic assistant: "))

        AppFile.objects.filter(project=project, path=DESIGN_PATH).update(content="# Ours")
        AppProject.objects.filter(pk=project.pk).update(name="Vet line")
        self.assertTrue(tasks.generate_app_repository(project.pk))
        files = self.paths(project)
        self.assertEqual(files[DESIGN_PATH], "# Ours")
        self.assertTrue(files["CLAUDE.md"].startswith("# Vet line: "))
        self.assertIn("skills/vet-line-development/SKILL.md", files)
        self.assertNotIn("skills/clinic-assistant-development/SKILL.md", files)

        AppFile.objects.filter(project=project, path="src/core/.gitkeep").update(kind="Guardrail", name="a")
        self.assertFalse(tasks.generate_app_repository(project.pk))

    def test_the_template_beside_a_changed_file(self):
        """A file that the person changed, or already had, keeps its text, and the template's is kept for App Builder."""
        project = self.new_project("Clinic assistant")
        AppFile.objects.create(project=project, path="CLAUDE.md", content="Mine.", written_at=timezone.now())
        self.assertFalse(ProjectContext.from_project(project, 0).guidance.is_ready)
        self.assertTrue(tasks.generate_app_repository(project.pk))
        skill = AppFile.objects.get(project=project, path="skills/clinic-assistant-development/SKILL.md")
        skill.keep_template_text()
        skill.content = "My skill."
        skill.save()
        self.assertEqual(self.paths(project)["CLAUDE.md"], "Mine.")
        context = ProjectContext.from_project(project, 0)
        self.assertTrue(context.guidance.claude_md.startswith("# Clinic assistant: "))
        self.assertIn("clinic-assistant-development", context.guidance.skills)

        # after a rename, App Builder has the template's new text, and the skill with the earlier name is the person's.
        AppProject.objects.filter(pk=project.pk).update(name="Vet line")
        self.assertTrue(tasks.generate_app_repository(project.pk))
        self.assertEqual(self.paths(project)["CLAUDE.md"], "Mine.")
        self.assertEqual(self.paths(project)[skill.path], "My skill.")
        context = ProjectContext.from_project(project, 0)
        self.assertTrue(context.guidance.claude_md.startswith("# Vet line: "))
        self.assertEqual(list(context.guidance.skills), ["vet-line-development"])

    def test_a_name_that_is_code(self):
        """Cookiecutter renders its answers as Jinja templates: a person's text must never run."""
        project = self.new_project("{{ 6 * 7 }} {% raw %} {# x #}")
        AppProject.objects.filter(pk=project.pk).update(description="Costs {{ 6 * 7 }}.\nNew line {{ cookiecutter }}")
        self.assertTrue(tasks.generate_app_repository(project.pk))
        text = self.paths(project)["CLAUDE.md"]
        self.assertEqual(text, "# 6 * 7 % raw % # x #: Costs 6 * 7 . New line cookiecutter")

    def test_names_that_are_not_yaml(self):
        """Whatever an app is called, its next prompt has the project's skill."""
        for name in ["Clinic: Front Desk", "Clinic #1 - 'night' line", '"Quoted" & more: 100%', "[Beta] *Vet* line"]:
            with self.subTest(name=name):
                project = self.new_project(name)
                self.assertTrue(tasks.generate_app_repository(project.pk))
                context = ProjectContext.from_project(project, 0)
                self.assertIn(f"any change to the {name} repository.", context.guidance.instructions())

    def test_a_rename_while_it_is_generated(self):
        project = self.new_project()

        def rename(answers):
            AppProject.objects.filter(pk=project.pk).update(name="Newer")
            return {"CLAUDE.md": answers["project_name"]}

        with patch.object(tasks, "generate_files", side_effect=rename):
            self.assertFalse(tasks.generate_app_repository(project.pk))
        with patch.object(
            tasks, "generate_files", side_effect=lambda _: AppProject.objects.get(pk=project.pk).delete()
        ):
            self.assertFalse(tasks.generate_app_repository(project.pk))

    def test_prefixes(self):
        """The names of an app's resources start with whole words of its name."""
        cases = {
            "Clinic front desk": "clinic_front_desk",
            "Clinic Reception and Visit Letters": "clinic_reception_and_visit",
            "Clinic reception and the visits": "clinic_reception_and_the",
            "Reception desk for the clinics x": "reception_desk_for_the_clinics",
            "x" * 40: "x" * 30,
        }
        for name, prefix in cases.items():
            with self.subTest(name=name):
                self.assertEqual(repositories.prefix_of(name), prefix)

    def test_slugs(self):
        """Every slug is one that the template accepts."""
        cases = {
            "Clinic Front Desk": "clinic-front-desk",
            "Café_réservé -- 2": "cafe-reserve-2",
            "24h Vet": "app-24h-vet",
            "予約": "app",
            "x" * 80: "x" * repositories.MAXIMUM_SLUG_LENGTH,
        }
        for name, slug in cases.items():
            with self.subTest(name=name):
                self.assertEqual(repositories.slug_of(name), slug)
