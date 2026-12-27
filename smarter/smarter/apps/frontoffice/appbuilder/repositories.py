"""
Generating the repository: how a new project gets its first files.

From the start, a project has the files of a real git repository. Smarter generates the files from smarter-cookiecutter,
a template that is a repository of its own (ADR-052):

- **Instructions for AI agents**: ``CLAUDE.md``, and the Agent Skills in ``skills/``. App Builder follows these
  instructions, and so does Claude Code if the user continues the work there.
  :mod:`~smarter.apps.frontoffice.appbuilder.assistant.guidance` explains how App Builder uses them.
- **Permission rules**, which determine what an AI agent may do in the repository.
- **The app's own files**: ``docs/Design.md``, and the directories of ``src/`` for the manifests.

A user who connects a folder on their computer receives the same files.

**How it works**

A Celery task, in :mod:`~smarter.apps.frontoffice.appbuilder.tasks.repositories`, calls the two main functions of this
module:

1. :func:`answers_of` determines the values of the template's variables, such as the app's name.
2. :func:`generate_files` runs Cookiecutter with those values in a temporary folder, and returns the text of each file.
   The task then saves the files in the database.

For example, an app named "Clinic front desk" gets these values:

.. code-block:: python

   slug_of("Clinic front desk")  # "clinic-front-desk", the name of the repository
   prefix_of("Clinic front desk")  # "clinic_front_desk", the prefix of the names of the app's resources

**Security**

Cookiecutter executes code in the worker, in two ways, and Smarter restricts both:

- **The template's hooks are Python programs.** ``smarter_settings.app_appbuilder_template_version`` pins the template
  to one release, so a later change to the template cannot run code on the platform.
- **Cookiecutter evaluates each value as a Jinja template.** A malicious app name could contain a Jinja expression.
  :func:`plain_answer` removes the braces with which every Jinja expression begins, so ``{{ clinic }}`` becomes
  ``clinic``.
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
"""The maximum length of a repository's name, in characters."""

MAXIMUM_PREFIX_LENGTH = 30
"""The maximum length, in characters, of the prefix of resource names, which the template enforces."""

BRACES = str.maketrans("", "", "{}")
"""A translation table that removes braces from text.

See :func:`plain_answer`.
"""


def plain_answer(text: str) -> str:
    """
    Sanitize text for use as the value of a template variable.

    Cookiecutter renders each value as a Jinja template, so an app named ``{{ ... }}`` could execute arbitrary code in
    the worker. Every Jinja expression, statement and comment starts with a brace, so removing all braces prevents this.

    :param text: Text that a user, or App Builder, wrote.
    :returns: The text on a single line, without braces.
    """
    without_braces = text.translate(BRACES)
    return " ".join(without_braces.split())


def slug_of(name: str) -> str:
    """
    Return the repository name for an app, e.g. ``clinic-front-desk`` for "Clinic front desk".

    :param name: The app's name, in any language.
    :returns: Words of ASCII letters and digits, separated by hyphens, starting with a letter.
    """
    # slugify removes non-ASCII characters, but keeps underscores.
    words = slugify(name).replace("_", " ").replace("-", " ").split()
    slug = "-".join(words)
    if not slug or not slug[0].isalpha():
        slug = f"app-{slug}"
    return slug[:MAXIMUM_SLUG_LENGTH].strip("-")


def prefix_of(name: str) -> str:
    """
    Return the prefix for the names of an app's resources, e.g. ``clinic_front_desk`` for "Clinic front desk".

    :param name: The app's name.
    :returns: The prefix, without a trailing underscore. A prefix that is too long is truncated at a word boundary if
        possible.
    """
    prefix = slug_of(name).replace("-", "_")
    if len(prefix) <= MAXIMUM_PREFIX_LENGTH:
        return prefix
    # include one additional character, so that a word that ends exactly at the limit is not dropped.
    start = prefix[: MAXIMUM_PREFIX_LENGTH + 1]
    whole_words = start.rpartition("_")[0]
    return whole_words or prefix[:MAXIMUM_PREFIX_LENGTH]


def answers_of(project: AppProject) -> dict[str, str]:
    """
    Return the values of the template's variables for a project.

    Variables that are not included use the template's defaults.

    :param project: The project.
    :returns: The values, by the name of the variable.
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
    Read the files of a generated repository.

    :param root: The root directory of the repository.
    :returns: The text of each file, by its path in the repository. ``.claude/skills`` is excluded, because it is a
        symbolic link to ``skills/``, or a copy of it.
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

    :param answers: The values of the template's variables, by name.
    :returns: The text of each file, by its path in the repository.
    :raises cookiecutter.exceptions.CookiecutterException: If the template cannot be retrieved, or rejects a value.
    """
    with tempfile.TemporaryDirectory(prefix="app-builder-") as folder:
        work = Path(folder)
        output = work / "output"
        # by default, Cookiecutter stores its clones and the last values in the home directory, which is read-only in a
        # pod.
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
