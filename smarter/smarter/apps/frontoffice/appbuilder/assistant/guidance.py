"""
The guidance that App Builder defers to: its project's ``CLAUDE.md``, skills and permissions (ADR-052).

They are the files that Claude Code works from in a clone of the repository. ``CLAUDE.md`` and the list of the skills are
part of every prompt, and a tool opens a skill. The catalogue of Smarter's kinds is in every prompt in full, because every
design starts with it, and an LLM that has to remember to open it sometimes doesn't. Only a file that is as the pinned template generated it counts, so that
one that came from somewhere else can't instruct App Builder.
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
"""What the LLM reads until the worker has generated the repository."""


@dataclass(frozen=True)
class Skill:
    """An Agent Skill of the project."""

    name: str
    description: str
    content: str
    """The whole ``SKILL.md``."""


def front_matter_value(skill: str, key: str) -> str:
    """
    Return a value of a skill's front matter, e.g. its description.

    The front matter looks like YAML, but each value is plain text on one line, which may hold a colon: the description of
    a project's own skill has the app's name in it, e.g. "Clinic: Front Desk". A YAML parser refuses that, so the line
    is read as it is.

    :param skill: The text of its ``SKILL.md``.
    :param key: The key, ``name`` or ``description``.
    :returns: The value, or empty if it has none.
    """
    prefix = f"{key}:"
    for line in skill.splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return ""


def read_skill(content: str) -> Skill:
    """
    Read a skill.

    :param content: Its ``SKILL.md``, which starts with front matter between two lines of ``---``.
    :returns: The skill.
    """
    name = front_matter_value(content, "name")
    description = front_matter_value(content, "description")
    return Skill(name=name, description=description, content=content)


@dataclass(frozen=True)
class Guidance:
    """The guidance of one project."""

    claude_md: str = ""
    skills: dict[str, Skill] = field(default_factory=dict)
    permissions: Permissions = field(default_factory=Permissions)

    @classmethod
    def from_files(cls, files: dict[str, str]) -> "Guidance":
        """
        Find the guidance among a project's files.

        :param files: The text of each file that is as the template generated it, by its path.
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
        """Whether the project's repository was generated."""
        return bool(self.claude_md)

    def instructions(self) -> str:
        """
        Return the guidance's part of the system prompt.

        :returns: ``CLAUDE.md``, each skill's name and description, and the catalogue of kinds.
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
