"""
Smarter's own skills, architecture decision records, documentation and source code, which App Builder defers to.

They are the files that an AI agent has in a clone of Smarter's repository, ``CLAUDE.md`` included. The Dockerfile
copies them into the image, so App Builder reads those of the version that it runs on, and not those of another branch or
release. Each prompt lists every skill and every ADR, and two tools search and read the files, the source code too.

A path is the file's in the repository, e.g. ``docs/source/adr/054-app-storage.rst``.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from django.conf import settings

from smarter.apps.backoffice.mcpserver.services.manifests import (
    find_kind,
    manifest_example,
    manifest_kinds,
)
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.conf import smarter_settings

from .base import AppToolResult, invalid
from .tools import (
    ExampleManifestsArguments,
    ReadReferenceArguments,
    SearchReferencesArguments,
)

HOME: Path = Path(settings.BASE_DIR).parent.parent
"""The folder of the image that holds Smarter's code, ``smarter/``, and the files below."""

REFERENCE_FOLDER = HOME / "reference"
"""Where the Dockerfile puts ``CLAUDE.md``, ``skills/`` and ``docs/source/``."""

SOURCE_FOLDERS = ("smarter/smarter/apps", "smarter/smarter/common", "smarter/smarter/lib")
"""The source code that may be read: that of the public repository."""

DOCS_FOLDER = "docs/source"
ADR_FOLDER = "docs/source/adr"
RESOURCES_FOLDER = "docs/source/smarter-resources"

KIND_PAGES = {
    SAMKinds.ACCOUNT.value: "smarter-account",
    SAMKinds.USER.value: "smarter-account",
    SAMKinds.BUDGET.value: "smarter-budget",
    SAMKinds.SECRET.value: "smarter-secret",
    SAMKinds.AUTH_TOKEN.value: "smarter-authtoken",
    SAMKinds.CUSTOM_DOMAIN.value: "smarter-custom-domain",
    SAMKinds.DATABASE.value: "smarter-database",
    SAMKinds.FILE_STORE.value: "smarter-file-store",
    SAMKinds.SQL_CONNECTION.value: "smarter-connection",
    SAMKinds.API_CONNECTION.value: "smarter-connection",
    SAMKinds.STATIC_PLUGIN.value: "llmtool/plugin/static",
    SAMKinds.SQL_PLUGIN.value: "llmtool/plugin/sql",
    SAMKinds.API_PLUGIN.value: "llmtool/plugin/api",
    SAMKinds.SKILL_PLUGIN.value: "llmtool/plugin/skill",
    SAMKinds.WEBSEARCH_PLUGIN.value: "llmtool/plugin/websearch",
    SAMKinds.IMAGE_SEARCH_PLUGIN.value: "llmtool/plugin/image-search",
    SAMKinds.FILE_LIBRARY_PLUGIN.value: "llmtool/plugin/file-library",
    SAMKinds.MCP_CLIENT.value: "smarter-mcpclient",
    SAMKinds.VECTORSTORE.value: "smarter-vectorstore",
    SAMKinds.VECTORSEARCH.value: "smarter-vectorsearch",
    SAMKinds.GUARDRAIL.value: "smarter-guardrail",
    SAMKinds.PROMPT.value: "smarter-prompt",
    SAMKinds.PROVIDER.value: "smarter-provider",
    SAMKinds.PROXY.value: "smarter-proxy",
    SAMKinds.LLM_HOST.value: "smarter-llmhost",
    SAMKinds.LLM_HOST_COMPUTE.value: "smarter-llmhost",
    SAMKinds.LLM_CLIENT.value: "smarter-llmclient",
    SAMKinds.INTERVIEW.value: "smarter-interview",
    SAMKinds.CATALOG.value: "smarter-catalog",
    SAMKinds.ORCHESTRATOR.value: "smarter-orchestrator",
}
"""The documentation page of each kind, in :data:`RESOURCES_FOLDER`.

Related kinds may share one.
"""

SKILLS_FOLDER = "skills"
GUIDANCE_PATH = "CLAUDE.md"

SUFFIXES = {".json", ".md", ".py", ".rst", ".sh", ".tpl", ".yaml", ".yml"}
"""The text files that may be read, by their suffix."""

MAXIMUM_RESULT = 40_000
"""The most characters that one read returns.

A longer file is read in parts.
"""

MAXIMUM_MATCHES = 20
"""The most files that a search returns."""

MAXIMUM_LINE = 240
"""The most characters of a matching line that a search shows."""


class UnknownReferenceError(ValueError):
    """A path that is none of the reference files."""


@dataclass(frozen=True)
class ReferenceMatch:
    """A file that a search found."""

    path: str
    score: int
    line_number: int
    line: str


def filespec_of(path: str) -> Path:
    """
    Return where the image has a reference file or folder.

    :param path: Its path in Smarter's repository.
    :returns: The file or folder, which exists.
    :raises UnknownReferenceError: If the path isn't one of the reference files, or there is no such file.
    """
    clean = path.strip().strip("/")
    is_source = any(clean == folder or clean.startswith(f"{folder}/") for folder in SOURCE_FOLDERS)
    root = HOME if is_source else REFERENCE_FOLDER
    filespec = (root / clean).resolve()
    allowed = [HOME / folder for folder in SOURCE_FOLDERS] if is_source else [REFERENCE_FOLDER]
    # resolve() follows ".." and links, so a path that leaves these folders is refused here.
    is_inside = any(filespec.is_relative_to(folder.resolve()) for folder in allowed)
    is_hidden = any(part.startswith(".") for part in Path(clean).parts)
    if not is_inside or is_hidden or not filespec.exists():
        raise UnknownReferenceError(f"path: Smarter has no reference file {path}. Search for it.")
    if filespec.is_file() and filespec.suffix not in SUFFIXES:
        raise UnknownReferenceError(f"path: {path} isn't a text file.")
    return filespec


def files_in(folder: str) -> Iterator[tuple[str, Path]]:
    """
    Find the reference files in a folder and its subfolders.

    :param folder: The folder's path in Smarter's repository, or empty for every reference file.
    :returns: Each file's path in the repository, and where the image has it.
    :raises UnknownReferenceError: If there is no such folder.
    """
    folders = [folder]
    if not folder:
        folders = [GUIDANCE_PATH, SKILLS_FOLDER, DOCS_FOLDER, *SOURCE_FOLDERS]
    for name in folders:
        top = filespec_of(name)
        filespecs = [top] if top.is_file() else sorted(top.rglob("*"))
        clean = name.strip().strip("/")
        for filespec in filespecs:
            if filespec.suffix not in SUFFIXES or not filespec.is_file():
                continue
            relative = filespec.relative_to(top).as_posix()
            path = clean if relative == "." else f"{clean}/{relative}"
            yield path, filespec


def match_of(path: str, text: str, words: list[str]) -> ReferenceMatch | None:
    """
    Compare a file with the words of a search.

    :param path: The file's path.
    :param text: Its text.
    :param words: The words, in lower case.
    :returns: The file with its best line, or None if it has none of the words.
    """
    score = 0
    lower_path = path.lower()
    lower_text = text.lower()
    for word in words:
        count = lower_text.count(word)
        # a file that has every word beats one that repeats a single word, and a word in the path counts most.
        score += min(count, 10)
        if count:
            score += 20
        if word in lower_path:
            score += 30
    if score == 0:
        return None
    best_number = 1
    best_line = ""
    best_words = 0
    for number, line in enumerate(text.splitlines(), start=1):
        lower_line = line.lower()
        found = sum(1 for word in words if word in lower_line)
        if found > best_words:
            best_number = number
            best_line = line.strip()[:MAXIMUM_LINE]
            best_words = found
    return ReferenceMatch(path=path, score=score, line_number=best_number, line=best_line)


def search(query: str, folder: str = "") -> list[ReferenceMatch]:
    """
    Search the reference files for words.

    :param query: The words.
    :param folder: The folder to search, or empty for all of them.
    :returns: The files that match best, the best first.
    :raises UnknownReferenceError: If there is no such folder.
    """
    words = list(dict.fromkeys(re.findall(r"\w+", query.lower())))
    matches = []
    for path, filespec in files_in(folder):
        text = filespec.read_text(encoding="utf-8", errors="replace")
        match = match_of(path, text, words)
        if match is not None:
            matches.append(match)
    matches.sort(key=lambda match: (-match.score, match.path))
    return matches[:MAXIMUM_MATCHES]


def read(path: str, start_line: int = 1) -> tuple[str, str]:
    """
    Read a reference file, or list a folder.

    :param path: Its path in Smarter's repository.
    :param start_line: The first line to read, counted from 1.
    :returns: The text, and a note that says where the next part starts, or empty if this is the end.
    :raises UnknownReferenceError: If there is no such file.
    """
    filespec = filespec_of(path)
    if filespec.is_dir():
        clean = path.strip().strip("/")
        names = []
        for entry in sorted(filespec.iterdir()):
            is_shown = entry.is_dir() or entry.suffix in SUFFIXES
            if is_shown and not entry.name.startswith((".", "__")):
                names.append(f"{clean}/{entry.name}{'/' if entry.is_dir() else ''}")
        return "\n".join(names), "This is a folder. These are its files and folders."
    lines = filespec.read_text(encoding="utf-8", errors="replace").splitlines()
    taken: list[str] = []
    size = 0
    for line in lines[start_line - 1 :]:
        size += len(line) + 1
        if taken and size > MAXIMUM_RESULT:
            next_line = start_line + len(taken)
            return "\n".join(taken), f"The file has {len(lines)} lines. Read on with startLine {next_line}."
        taken.append(line)
    return "\n".join(taken), ""


def description_of(skill: str) -> str:
    """
    Return what a skill says about itself.

    A skill's front matter looks like YAML, but a description is written as plain text on one line, colons included,
    which a YAML parser refuses. So the line is read as it is.

    :param skill: The text of its ``SKILL.md``.
    :returns: The description, or empty if it has none.
    """
    prefix = "description:"
    for line in skill.splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return ""


def docs_text() -> str:
    """
    Return how to link a person to a page of the documentation site, for the system prompt.

    The site is built from ``docs/source/``, so a page's address follows from its file.

    :returns: The site's address, with an example.
    """
    site = str(smarter_settings.platform_branding_docs_url).rstrip("/")
    pages = [f"- {kind}: `{RESOURCES_FOLDER}/{page}.rst`" for kind, page in KIND_PAGES.items()]
    return (
        f"The documentation site, {site}/, is built from `{DOCS_FOLDER}/`, so search and read the pages there. To show the "
        f"person one, link to it: `{DOCS_FOLDER}/smarter-resources/smarter-database.rst` is "
        f"{site}/smarter-resources/smarter-database.html. Link only to a page whose file you found. The site also has a "
        "search box, for a person who wants to look around.\n\nEvery kind of resource has a page. Read it before you write "
        "your first manifest of the kind:\n\n" + "\n".join(pages)
    )


@lru_cache(maxsize=1)
def index_text() -> str:
    """
    Return the list of Smarter's skills and ADRs, for the system prompt.

    The files are part of the image, so the list never changes while the process runs.

    :returns: Each one's path with what it is about, or empty if the image has no reference files.
    """
    if not (REFERENCE_FOLDER / GUIDANCE_PATH).is_file():
        return ""
    adrs = []
    for filespec in sorted((REFERENCE_FOLDER / ADR_FOLDER).glob("*.rst")):
        title = filespec.read_text(encoding="utf-8").splitlines()[0]
        adrs.append(f"- `{ADR_FOLDER}/{filespec.name}`: {title}")
    skills = []
    for filespec in sorted((REFERENCE_FOLDER / SKILLS_FOLDER).glob("*/SKILL.md")):
        description = description_of(filespec.read_text(encoding="utf-8"))
        skills.append(f"- `{SKILLS_FOLDER}/{filespec.parent.name}/SKILL.md`: {description}")
    parts = [
        "## Smarter's own guidance, which you defer to",
        "These files are Smarter's own, of the version that runs here. Your tools read and search them, with the rest of "
        f"the documentation in `docs/source/`, Smarter's {GUIDANCE_PATH}, and the source code in "
        f"{', '.join(f'`{folder}/`' for folder in SOURCE_FOLDERS)}. What they say about Smarter's resources, their design "
        "and their limits binds you, over what you remember and over what another source says. Their steps for changing "
        "Smarter itself, e.g. its git, Docker and test commands, are for the people who develop Smarter.",
        "### The documentation site\n\n" + docs_text(),
        "### Architecture decision records (ADRs)\n\n" + "\n".join(adrs),
        "### Smarter's skills\n\n" + "\n".join(skills),
    ]
    return "\n\n".join(parts)


def example_manifests(names: list[str]) -> tuple[str, list[str]]:
    """
    Return the example manifests of kinds, as their brokers' ``example_manifest()`` write them.

    They are committed with the api's contract, whose tests check that each is its broker's, and valid.

    :param names: The kinds, in any case.
    :returns: The manifests, as YAML documents, and the names that aren't kinds.
    """
    documents = []
    unknown = []
    for name in names:
        kind = find_kind(name)
        if kind is None:
            unknown.append(name)
            continue
        documents.append(yaml.safe_dump(manifest_example(kind), sort_keys=False, allow_unicode=True))
    return "---\n".join(documents), unknown


class ReferenceTools:
    """The tools that search and read Smarter's own files, and its example manifests."""

    def examples(self, request: ExampleManifestsArguments) -> AppToolResult:
        """
        Return the example manifests of kinds.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the manifests.
        """
        content, unknown = example_manifests(request.kinds)
        message = ""
        if unknown:
            message = f"kinds: there is no {', '.join(unknown)}. The kinds are {', '.join(manifest_kinds())}."
        if not content:
            return invalid(message)
        return AppToolResult(status="found", message=message, content=content)

    def search(self, request: SearchReferencesArguments) -> AppToolResult:
        """
        Search the reference files.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the files that were found.
        """
        try:
            found = search(request.query, request.folder)
        except UnknownReferenceError as e:
            return invalid(str(e))
        matches = [f"{match.path}:{match.line_number}: {match.line}" for match in found]
        return AppToolResult(status="found", message="The best match first.", matches=list(matches))

    def read(self, request: ReadReferenceArguments) -> AppToolResult:
        """
        Read a reference file, or list a folder.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the text.
        """
        try:
            content, message = read(request.path, request.startLine)
        except UnknownReferenceError as e:
            return invalid(str(e))
        return AppToolResult(status="found", message=message, content=content)


__all__ = [
    "UnknownReferenceError",
    "ReferenceMatch",
    "ReferenceTools",
    "example_manifests",
    "index_text",
    "read",
    "search",
]
