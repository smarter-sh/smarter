"""
Guidance: how App Builder knows the right way to build an app.

Assume that the LLM knows nothing about how to design and build a Smarter app. Smarter teaches the LLM with a set of instructions, which
Smarter generates from a template when the user creates a project (ADR-052). The instructions are part of the project's files:

- **The rules**, in ``CLAUDE.md``, say how to work on the project.
- **The skills**, in the ``skills`` folder, each say how to do one kind of work. For example, the ``smarter-app-architecture`` skill
  says how to design an app.
- **The permission rules**, in ``.claude/settings.local.json``, say which files App Builder may read and change.
  :mod:`~smarter.apps.frontoffice.appbuilder.assistant.permissions` evaluates the permission rules.

Claude Code reads ``CLAUDE.md``, the skills and the permission rules too, so a user can continue to work on the app in Claude Code, with
the same instructions.

**How it works**

:meth:`Guidance.from_files` finds the instructions among the project's files. :meth:`Guidance.instructions` then injects the following
into the system prompt, the instructions that the LLM gets with every message:

- **All of** ``CLAUDE.md``.
- **The name and description of each skill.** The description says when to use the skill. The LLM reads the rest of a skill with the
  ``smarter_app_open_skill`` tool, when it needs the skill.
- **All of the** ``smarter-app-kinds`` **skill**, which says which kind of SAM resource to use for which purpose. App Builder needs the
  ``smarter-app-kinds`` skill for every app, because every app consists of SAM resources.

**Security**

App Builder obeys ``CLAUDE.md`` and the skills, so an attacker who could change ``CLAUDE.md`` or a skill could control App Builder.
Smarter therefore gives the LLM only the versions that Smarter generated. If anyone changes ``CLAUDE.md`` or a skill, App Builder
continues to follow the generated version, which Smarter keeps in ``AppFile.generated_content``. The system prompt names each changed file,
and App Builder can read the changed file as information about the project. The user may change the permission rules, and Smarter always uses
the user's version.
``ProjectContext.from_project()``, in ``context.py``, selects the files that Smarter passes to :meth:`Guidance.from_files`.
"""

from dataclasses import dataclass, field

from smarter.apps.frontoffice.appbuilder.const import (
    GUIDANCE_PATH,
    KINDS_SKILL,
    PERMISSIONS_PATH,
    SKILL_FILE_NAME,
    SKILLS_FOLDER,
)

from .permissions import Permissions

NOT_READY = (
    "The project's repository, with its CLAUDE.md and its skills, is still being generated. Continue the interview and "
    "the design. You can write manifests from the person's next message on."
)
"""The message that the LLM receives until a worker has generated the project's repository."""


@dataclass(frozen=True)
class Skill:
    """
    One of the project's skills, which contains the instructions for one kind of work.

    Smarter injects the skill's ``name`` and ``description`` into the system prompt. The LLM reads the skill's ``content`` with the
    ``smarter_app_open_skill`` tool.
    """

    name: str
    description: str
    content: str
    """The complete text of the skill's ``SKILL.md``."""


def front_matter_value(skill: str, key: str) -> str:
    """
    Return a value from a skill's front matter, such as its description.

    The front matter resembles YAML, but its values are unquoted, single-line text that may contain colons. For example,
    the description of a project's own skill includes the app's name, which may be "Clinic: Front Desk". A YAML parser
    would reject such a value, so the line is parsed as plain text.

    :param skill: The text of the skill's ``SKILL.md``.
    :param key: The key to look up, e.g. ``name`` or ``description``.
    :returns: The value, or an empty string if the key is not present.
    """
    prefix = f"{key}:"
    for line in skill.splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return ""


def read_skill(content: str) -> Skill:
    """
    Parse a skill.

    :param content: The text of the skill's ``SKILL.md``, which begins with front matter delimited by ``---`` lines.
    :returns: The skill.
    """
    name = front_matter_value(content, "name")
    description = front_matter_value(content, "description")
    return Skill(name=name, description=description, content=content)


@dataclass(frozen=True)
class Guidance:
    """
    The project's ``CLAUDE.md``, skills and permission rules.

    When a user creates a project, a Celery worker generates the project's files, including ``CLAUDE.md``, the skills and the
    permission rules. :attr:`is_ready` is False until the Celery worker finishes. In the meantime, :meth:`instructions` tells the LLM
    to continue the interview with the user and the design of the app.
    """

    claude_md: str = ""
    skills: dict[str, Skill] = field(default_factory=dict)
    permissions: Permissions = field(default_factory=Permissions)

    @classmethod
    def from_files(cls, files: dict[str, str]) -> "Guidance":
        """
        Extract the guidance from a project's files.

        :param files: The text of each trusted file, keyed by its path. This is the text that the template generated, and
            the permission rules, which the user may edit.
        :returns: The guidance.
        """
        skills = {}
        for path, content in files.items():
            if path.startswith(SKILLS_FOLDER) and path.endswith(f"/{SKILL_FILE_NAME}"):
                skill = read_skill(content)
                skills[skill.name] = skill
        return cls(
            claude_md=files.get(GUIDANCE_PATH, ""),
            skills=skills,
            permissions=Permissions.from_json(files.get(PERMISSIONS_PATH, "")),
        )

    @property
    def is_ready(self) -> bool:
        """Whether the project's repository has been generated."""
        return bool(self.claude_md or self.skills)

    def instructions(self) -> str:
        """
        Compose the guidance's section of the system prompt.

        :returns: The text of ``CLAUDE.md``, the name and description of each skill, and the catalogue of kinds. Until
            the repository has been generated, the section contains only :data:`NOT_READY`.
        """
        if not self.is_ready:
            return f"## The project's guidance\n\n{NOT_READY}"
        lines = [f"- `{skill.name}`: {skill.description}" for skill in self.skills.values()]
        parts = ["## The project's guidance, which you defer to"]
        # a project whose CLAUDE.md was changed before Smarter kept the template's text has the skills only.
        if self.claude_md:
            parts.append(
                f"This is the project's {GUIDANCE_PATH}. It binds you, as it binds every AI agent that works in the "
                "repository: read what it tells you to read before you design or write, and follow it over what you remember. "
                "Its commands run on the person's own computer: with your tool while their folder is connected, or else by "
                "the person."
            )
            parts.append(f'<file path="{GUIDANCE_PATH}">\n{self.claude_md}\n</file>')
        parts.append(
            "### Your skills\n\nOpen one with your tool before the work that it is about:\n\n" + "\n".join(lines)
        )
        catalogue = self.skills.get(KINDS_SKILL)
        if catalogue is not None:
            parts.append(
                f"### The catalogue of kinds\n\nThis is the skill `{KINDS_SKILL}`, already open. Start every design "
                "decision here: find the kind that meets the need before you suggest anything else."
            )
            parts.append(f'<skill name="{KINDS_SKILL}">\n{catalogue.content}\n</skill>')
        return "\n\n".join(parts)


__all__ = ["NOT_READY", "Guidance", "Skill", "front_matter_value", "read_skill"]
