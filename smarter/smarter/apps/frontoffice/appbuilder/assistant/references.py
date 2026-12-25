"""
Access to Smarter's own skills, architecture decision records (ADRs), documentation and source code.

These are the files that an AI agent would have in a clone of Smarter's repository, including its ``CLAUDE.md``, and App
Builder treats them as authoritative. The Dockerfile copies them into the image, so App Builder always reads the files
of the version that is running, rather than those of another branch or release. The system prompt lists every skill and
every ADR, and the LLM searches and reads the files with tools. A further tool returns the example manifest of each
kind.

Paths are relative to the root of Smarter's repository, e.g. ``docs/source/adr/054-app-storage.rst``.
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
from .guidance import front_matter_value
from .tools import (
    ExampleManifestsArguments,
    ReadReferenceArguments,
    SearchReferencesArguments,
)

HOME: Path = Path(settings.BASE_DIR).parent.parent
"""The directory in the image that contains Smarter's source code, ``smarter/``, and the reference files."""

REFERENCE_FOLDER = HOME / "reference"
"""The directory to which the Dockerfile copies ``CLAUDE.md``, ``skills/`` and ``docs/source/``."""

SOURCE_FOLDERS = ("smarter/smarter/apps", "smarter/smarter/common", "smarter/smarter/lib")
"""The source code directories that may be read.

Their contents are public, in Smarter's repository.
"""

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
"""The documentation page of each kind, relative to :data:`RESOURCES_FOLDER` and without its extension.

Related kinds may share a page.
"""

SKILLS_FOLDER = "skills"
GUIDANCE_PATH = "CLAUDE.md"

SUFFIXES = {".json", ".md", ".py", ".rst", ".sh", ".tpl", ".yaml", ".yml"}
"""The file name extensions of the text files that may be read."""

MAXIMUM_RESULT = 40_000
"""The maximum number of characters that a single read returns.

A longer file must be read in several parts.
"""

MAXIMUM_MATCHES = 20
"""The maximum number of files that a search returns."""

MAXIMUM_LINE = 240
"""The maximum number of characters to include from a matching line."""


class UnknownReferenceError(ValueError):
    """Raised when a path does not identify a readable reference file or folder."""


@dataclass(frozen=True)
class ReferenceMatch:
    """A file that matches a search, with its most relevant line."""

    path: str
    score: int
    line_number: int
    line: str


def filespec_of(path: str) -> Path:
    """
    Resolve a repository path to a location in the image.

    :param path: The path in Smarter's repository.
    :returns: The location of the file or folder, which is guaranteed to exist.
    :raises UnknownReferenceError: If the path does not exist, is outside of the reference folders, contains a hidden
        file or folder, or is not a text file.
    """
    clean = path.strip().strip("/")
    is_source = any(clean == folder or clean.startswith(f"{folder}/") for folder in SOURCE_FOLDERS)
    root = HOME if is_source else REFERENCE_FOLDER
    filespec = (root / clean).resolve()
    allowed = [HOME / folder for folder in SOURCE_FOLDERS] if is_source else [REFERENCE_FOLDER]
    # resolve() has expanded ".." and symbolic links, so this rejects any path that escapes the allowed folders.
    is_inside = any(filespec.is_relative_to(folder.resolve()) for folder in allowed)
    is_hidden = any(part.startswith(".") for part in Path(clean).parts)
    if not is_inside or is_hidden or not filespec.exists():
        raise UnknownReferenceError(f"path: Smarter has no reference file {path}. Search for it.")
    if filespec.is_file() and filespec.suffix not in SUFFIXES:
        raise UnknownReferenceError(f"path: {path} isn't a text file.")
    return filespec


def files_in(folder: str) -> Iterator[tuple[str, Path]]:
    """
    Yield the reference files in a folder, recursively.

    :param folder: The folder's path in Smarter's repository, or an empty string for all reference files.
    :yields: Each file's path in the repository, and its location in the image.
    :raises UnknownReferenceError: If the folder does not exist.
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
    Score a file against the words of a search.

    :param path: The file's path.
    :param text: The file's text.
    :param words: The search terms, in lower case.
    :returns: The match, with the line that contains the most search terms, or None if neither the path nor the text
        contains any.
    """
    score = 0
    lower_path = path.lower()
    lower_text = text.lower()
    for word in words:
        count = lower_text.count(word)
        # repetitions count for at most 10 points, so that a file that contains more of the search terms ranks above one
        # that merely repeats a single term. A match in the path carries the most weight.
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
    Search the reference files.

    :param query: The words to search for.
    :param folder: The folder to search, or an empty string for all reference files.
    :returns: The best matches, at most :data:`MAXIMUM_MATCHES`, in descending order of relevance.
    :raises UnknownReferenceError: If the folder does not exist.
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
    Read a reference file, or list the contents of a folder.

    :param path: The path in Smarter's repository.
    :param start_line: The first line to return, counting from 1. It is ignored for a folder.
    :returns: The text, and a note for the LLM. The note states the line at which to continue if the text was truncated,
        or that the path is a folder. Otherwise it is empty.
    :raises UnknownReferenceError: If the path is not a readable reference file or folder.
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


def docs_text() -> str:
    """
    Compose the system prompt's instructions for linking to the documentation site.

    The site is built from ``docs/source/``, so the URL of a page can be derived from the path of its source file.

    :returns: The site's URL, an example of a link, and the documentation page of each kind.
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
    Compose the system prompt's index of Smarter's skills and ADRs.

    The result is cached for the lifetime of the process, because the files are part of the image and never change.

    :returns: The path of each ADR and skill, with its title or description, or an empty string if the image does not
        contain the reference files.
    """
    if not (REFERENCE_FOLDER / GUIDANCE_PATH).is_file():
        return ""
    adrs = []
    for filespec in sorted((REFERENCE_FOLDER / ADR_FOLDER).glob("*.rst")):
        title = filespec.read_text(encoding="utf-8").splitlines()[0]
        adrs.append(f"- `{ADR_FOLDER}/{filespec.name}`: {title}")
    skills = []
    for filespec in sorted((REFERENCE_FOLDER / SKILLS_FOLDER).glob("*/SKILL.md")):
        description = front_matter_value(filespec.read_text(encoding="utf-8"), "description")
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
    Return the example manifests of the given kinds, as generated by their brokers' ``example_manifest()``.

    The examples are part of the API contract that is committed to the repository. The contract's tests verify that each
    example is valid, and that it matches its broker's output.

    :param names: The names of the kinds, which are not case-sensitive.
    :returns: The manifests, as a multi-document YAML string, and the names that do not match any kind.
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
    """The tools that search and read Smarter's own files, and that return example manifests."""

    def examples(self, request: ExampleManifestsArguments) -> AppToolResult:
        """
        Return the example manifests of the requested kinds.

        :param request: The tool's arguments.
        :returns: The tool result, with the manifests. Unknown kinds are reported in its message.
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
        :returns: The tool result, with the path, line number and text of each match.
        """
        try:
            found = search(request.query, request.folder)
        except UnknownReferenceError as e:
            return invalid(str(e))
        matches = [f"{match.path}:{match.line_number}: {match.line}" for match in found]
        return AppToolResult(status="found", message="The best match first.", matches=list(matches))

    def read(self, request: ReadReferenceArguments) -> AppToolResult:
        """
        Read a reference file, or list the contents of a folder.

        :param request: The tool's arguments.
        :returns: The tool result, with the file's text or the folder's contents.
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
