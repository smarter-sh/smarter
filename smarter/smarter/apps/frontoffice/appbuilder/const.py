"""
Shared names and limits: the constants that more than one module of the App Builder app uses.

The constants are of three kinds:

- **The names of App Builder's own resources**, such as :data:`APP_BUILDER_LLMCLIENT_NAME`. ``manage.py
  initialize_app_builder`` creates the resources from the manifests in :data:`MANIFESTS_FOLDER`, and the rest of the app
  finds the resources by these names. A name therefore has to match the ``metadata.name`` of its manifest.
- **The paths of files in an app's repository**, such as :data:`DESIGN_PATH`. The smarter-cookiecutter template
  determines the paths.
- **Limits**, such as :data:`MAXIMUM_FILE_LENGTH`.
"""

import os

from django.utils.translation import gettext_noop

namespace = "appbuilder"
"""The app's label, which is also the namespace of its URLs."""

presentation_app_name = gettext_noop("App Builder")
"""The display name of the app, e.g. in the Django admin.

It is marked for translation here, and translated where it is displayed.
"""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The app's directory."""

MANIFESTS_FOLDER = os.path.join(HERE, "data", "manifests")
"""The directory that contains the manifests of App Builder's own resources."""

TASK_NAME_PREFIX = "smarter.apps.appbuilder.tasks"
"""The prefix of the names of the app's Celery tasks, e.g. ``smarter.apps.appbuilder.tasks.save_app_file``."""

APP_BUILDER_LLMCLIENT_NAME = "smarter_app_builder"
"""The name of App Builder's LLMClient, which is owned by the Smarter admin."""

APP_BUILDER_TEAM_NAME = "app_builder_team"
"""The name of the Orchestrator that runs App Builder's team, which is owned by the Smarter admin."""

TEAM_MEMBER_PREFIX = "app_builder_"
"""The prefix of the names of the team's LLMClients, e.g. ``app_builder_writer``."""

APP_BUILDER_USER_AGENT = "smarter-app-builder"
"""The user agent recorded on a project's chat session, which identifies App Builder as its origin."""

DESIGN_PATH = "docs/Design.md"
"""The path of an app's design document, relative to the root of its repository."""

ARCHITECTURE_PATH = "docs/ARCHITECTURE.svg"
"""The path of the app's architecture diagram, which Smarter generates from the app's manifests."""

GUIDANCE_PATH = "CLAUDE.md"
"""The path of the file that contains the repository's instructions for AI agents."""

SKILLS_FOLDER = "skills/"
"""The directory that contains the repository's Agent Skills."""

SKILL_FILE_NAME = "SKILL.md"
"""The name of the file that defines a skill, in the skill's own directory."""

KINDS_SKILL = "smarter-app-kinds"
"""The name of the skill that catalogues Smarter's resource kinds, which is included in full in every prompt."""

PERMISSIONS_PATH = ".claude/settings.local.json"
"""The path of the file that defines the permissions of AI agents in the repository."""

MAXIMUM_FILE_LENGTH = 60_000
"""The maximum length of a project file, in characters."""

TOOL_ROUNDS = 40
"""The maximum number of rounds of tool calls in a single response from App Builder.

The limit is high because one response may read skills, schemas and files, write a design and its manifests, and correct
validation errors.
"""

DEFAULT_PROJECT_NAME = gettext_noop("Untitled app")
"""The name of a project until the user, or App Builder, names it."""

GIT_REMINDER_DAYS = 90
"""The period, in days, during which App Builder does not repeat its introduction to git and GitHub.

The period starts when the user creates a project. See
:func:`~smarter.apps.frontoffice.appbuilder.projects.explains_git`.
"""
