"""Constants for the App Builder app."""

import os

from django.utils.translation import gettext_noop

namespace = "appbuilder"
presentation_app_name = gettext_noop("App Builder")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))

MANIFESTS_FOLDER = os.path.join(HERE, "data", "manifests")
"""The manifests of the resources that App Builder is made of."""

TASK_NAME_PREFIX = "smarter.apps.appbuilder.tasks"
"""The prefix of the Celery names of the app's tasks, e.g. ``smarter.apps.appbuilder.tasks.save_app_file``."""

APP_BUILDER_LLMCLIENT_NAME = "smarter_app_builder"
"""The name of App Builder's LLMClient, which the Smarter admin owns."""

APP_BUILDER_TEAM_NAME = "app_builder_team"
"""The name of the Orchestrator of App Builder's team, which the Smarter admin owns."""

TEAM_MEMBER_PREFIX = "app_builder_"
"""The start of the name of each LLMClient of the team, e.g. ``app_builder_writer``."""

APP_BUILDER_USER_AGENT = "smarter-app-builder"
"""The user agent of a project's chat session, which says what opened it."""

DESIGN_PATH = "docs/Design.md"
"""The path of an app's design document, in its project and in its repository."""

ARCHITECTURE_PATH = "docs/ARCHITECTURE.svg"
"""The path of the picture of what an app is built from, which Smarter draws from its manifests."""

GUIDANCE_PATH = "CLAUDE.md"
"""The path of the file that tells an AI agent how to work in the app's repository."""

SKILLS_FOLDER = "skills/"
"""The folder of the repository's Agent Skills."""

SKILL_FILE_NAME = "SKILL.md"
"""The name of the file that each skill's own folder has."""

KINDS_SKILL = "smarter-app-kinds"
"""The skill that is the catalogue of Smarter's kinds, which every prompt has in full."""

PERMISSIONS_PATH = ".claude/settings.local.json"
"""The path of the rules of what an AI agent may do."""

MAXIMUM_FILE_LENGTH = 60_000
"""The most characters of one of a project's files."""

TOOL_ROUNDS = 40
"""The most rounds of tool calls in one of App Builder's answers.

It reads skills, schemas and files, writes a design and its manifests, and corrects what the checks refuse.
"""

DEFAULT_PROJECT_NAME = gettext_noop("Untitled app")
"""The name of a project until the person, or App Builder, names it."""

GIT_REMINDER_DAYS = 90
"""How long after they last made an app a person is told about git and GitHub again, in days."""
