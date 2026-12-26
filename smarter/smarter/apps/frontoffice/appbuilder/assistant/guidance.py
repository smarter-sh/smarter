"""
The guidance that App Builder follows: the project's ``CLAUDE.md``, skills and permission rules (ADR-052).

These are the same files that Claude Code uses in a clone of the project's repository. Every system prompt includes
``CLAUDE.md`` and a list of the skills, which the LLM opens with a tool. The catalogue of SAM kinds is the exception: it
is included in full, because every design begins with it, and an LLM cannot be relied on to open it.

``CLAUDE.md`` and the skills are used only while they are unchanged since the pinned template generated them, so that
files from another source cannot instruct App Builder. The caller of :meth:`Guidance.from_files` is responsible for this
selection.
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
    """An Agent Skill of the project."""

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
    """The guidance of a project."""

    claude_md: str = ""
    skills: dict[str, Skill] = field(default_factory=dict)
    permissions: Permissions = field(default_factory=Permissions)

    @classmethod
    def from_files(cls, files: dict[str, str]) -> "Guidance":
        """
        Extract the guidance from a project's files.

        :param files: The text of each trusted file, keyed by its path. These are the files that are unchanged since the
            template generated them, and the permission rules, which the user may edit.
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
        return bool(self.claude_md)

    def instructions(self) -> str:
        """
        Compose the guidance's section of the system prompt.

        :returns: The text of ``CLAUDE.md``, the name and description of each skill, and the catalogue of kinds. Until
            the repository has been generated, the section contains only :data:`NOT_READY`.
        """
        if not self.is_ready:
            return f"## The project's guidance\n\n{NOT_READY}"
        lines = [f"- `{skill.name}`: {skill.description}" for skill in self.skills.values()]
        parts = [
            "## The project's guidance, which you defer to",
            f"This is the project's {GUIDANCE_PATH}. It binds you, as it binds every AI agent that works in the "
            "repository: read what it tells you to read before you design or write, and follow it over what you remember. "
            "Its commands run on the person's own computer: with your tool while their folder is connected, or else by "
            "the person.",
            f'<file path="{GUIDANCE_PATH}">\n{self.claude_md}\n</file>',
            "### Your skills\n\nOpen one with your tool before the work that it is about:\n\n" + "\n".join(lines),
        ]
        catalogue = self.skills.get(KINDS_SKILL)
        if catalogue is not None:
            parts.append(
                f"### The catalogue of kinds\n\nThis is the skill `{KINDS_SKILL}`, already open. Start every design "
                "decision here: find the kind that meets the need before you suggest anything else."
            )
            parts.append(f'<skill name="{KINDS_SKILL}">\n{catalogue.content}\n</skill>')
        return "\n\n".join(parts)


__all__ = ["NOT_READY", "Guidance", "Skill", "front_matter_value", "read_skill"]
