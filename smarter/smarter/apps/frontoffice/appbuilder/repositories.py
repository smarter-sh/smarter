"""
The repository of a project, which smarter-cookiecutter generates (ADR-052).

A project has the files of a real repository from its start: ``CLAUDE.md``, the Agent Skills in ``skills/``, the rules of
what an AI agent may do, ``docs/Design.md`` and the folders of ``src/``. App Builder works from them, as Claude Code does
in a clone, and they are the files that the person gets when they connect a folder.

The template is a pinned release, because its hooks are Python code that runs in the worker.
"""

import tempfile
from pathlib import Path

import yaml
from cookiecutter.main import cookiecutter
from django.utils.text import slugify

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import AppProject

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

MAXIMUM_SLUG_LENGTH = 50
"""The most characters of a repository's name."""

MAXIMUM_PREFIX_LENGTH = 30
"""The most characters of the prefix of the resources' names, which the template checks."""

BRACES = str.maketrans("", "", "{}")
"""What :func:`plain_answer` removes from an answer: every brace."""


def plain_answer(text: str) -> str:
    """
    Return a text that is safe as one of the template's answers.

    Cookiecutter renders each answer as a Jinja template, so an app that somebody named ``{{ ... }}`` would run their
    code in the worker. Every Jinja expression, statement and comment starts with a brace, so none is left in.

    :param text: What a person, or App Builder, wrote.
    :returns: The text in one line, without braces.
    """
    without_braces = text.translate(BRACES)
    return " ".join(without_braces.split())


def slug_of(name: str) -> str:
    """
    Return the repository's name for an app, e.g. ``clinic-front-desk`` for "Clinic front desk".

    :param name: The app's name, in any language.
    :returns: Words of ASCII letters and digits, separated by hyphens, the first of which starts with a letter.
    """
    # slugify drops every character that isn't ASCII, and keeps underscores.
    words = slugify(name).replace("_", " ").replace("-", " ").split()
    slug = "-".join(words)
    if not slug or not slug[0].isalpha():
        slug = f"app-{slug}"
    return slug[:MAXIMUM_SLUG_LENGTH].strip("-")


def prefix_of(name: str) -> str:
    """
    Return the prefix of the names of an app's resources, e.g. ``clinic_front_desk`` for "Clinic front desk".

    :param name: The app's name.
    :returns: The prefix, without the underscore that follows it. A long name is cut between two of its words.
    """
    prefix = slug_of(name).replace("-", "_")
    if len(prefix) <= MAXIMUM_PREFIX_LENGTH:
        return prefix
    # one more character than fits, so that a word that ends exactly at the limit is kept whole.
    start = prefix[: MAXIMUM_PREFIX_LENGTH + 1]
    whole_words = start.rpartition("_")[0]
    return whole_words or prefix[:MAXIMUM_PREFIX_LENGTH]


def answers_of(project: AppProject) -> dict[str, str]:
    """
    Return the answers to the template's questions for a project.

    The template has a default for each other one.

    :param project: The project.
    :returns: The answers, by question.
    """
    slug = slug_of(project.name)
    prefix = prefix_of(project.name)
    name = plain_answer(project.name) or slug
    organization = plain_answer(project.user_profile.account.company_name) or name
    answers = {
        "project_name": name,
        "project_slug": slug,
        "repository_name": slug,
        "resource_prefix": prefix,
        "organization_name": organization,
    }
    description = plain_answer(project.description)
    if description:
        answers["project_description"] = description
    return answers


def read_files(root: Path) -> dict[str, str]:
    """
    Read a generated repository's files.

    :param root: The repository.
    :returns: Each file's text, by its path in the repository. ``.claude/skills`` is a link to ``skills/``, or a copy of
        it, so its files are left out.
    """
    files = {}
    for filespec in sorted(root.rglob("*")):
        path = filespec.relative_to(root).as_posix()
        if path.startswith(".claude/skills") or not filespec.is_file():
            continue
        files[path] = filespec.read_text(encoding="utf-8")
    return files


def generate_files(answers: dict[str, str]) -> dict[str, str]:
    """
    Generate a repository from the pinned release of the template.

    :param answers: The answers to the template's questions.
    :returns: Each file's text, by its path in the repository.
    :raises cookiecutter.exceptions.CookiecutterException: If the template can't be read, or refuses an answer.
    """
    with tempfile.TemporaryDirectory(prefix="app-builder-") as folder:
        work = Path(folder)
        output = work / "output"
        # Cookiecutter keeps its clones and the last answers in the home folder, which a pod can't write to.
        config = {"cookiecutters_dir": str(work / "templates"), "replay_dir": str(work / "replay")}
        config_file = work / "config.yaml"
        config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
        root = cookiecutter(
            smarter_settings.app_appbuilder_template,
            checkout=smarter_settings.app_appbuilder_template_version,
            no_input=True,
            extra_context=answers,
            output_dir=str(output),
            config_file=str(config_file),
        )
        files = read_files(Path(root))
    logger.debug("generated a repository of %s files", len(files))
    return files


__all__ = ["answers_of", "generate_files", "plain_answer", "read_files", "slug_of"]
