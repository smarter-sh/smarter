"""
Discovery and Technical Reference: how App Builder learns what it can build an app with.

App Builder is an LLM that plans an app with a person. To make a good plan, it must know two things about Smarter:

1. **Discovery: What application building components are available.** An app is made of Smarter's SAM resources, such as an
   LLMClient, a Guardrail or a Secret. Smarter gives App Builder a list of every kind of SAM resource that exists, so that it
   plans with real parts instead of inventing them. :func:`docs_text` writes the list from ``SAMKinds``, the definition of
   every kind, so a new kind is in the list as soon as it is in ``SAMKinds``.

   ``SAMKinds`` is also the starting point for learning about each kind. For each it provides App Builder with:

   - **the kind's documentation page**, which the list shows beside the kind's name;
   - **a summary, written for people**, of what the kind is for and when to choose it;
   - **the location of its code**: the app that implements the kind, and the broker that applies its manifests;
   - **its connections to other kinds**: which ones it refers to, and which ones refer to it.

   The path of the documentation page and a one-line description are in App Builder's instructions, beside the kind's name.
   The summary, the location
   of the code and the connections to other kinds are in the file ``smarter_types/kinds/sam_kinds.py``, in the docstring
   of each kind. App Builder's instructions give it the path of this file too, and it opens the file with its
   ``smarter_app_read_reference`` tool. For example, this is what it reads about ``SAMKinds.SECRET``:

   .. code-block:: rst

      A credential, such as a password or an api key, that is stored encrypted, and that other resources name.

      A manifest that needs a credential has the name of a Secret, never the value, so it can be kept in version control
      and shared. The Secret's own manifest is the exception: it holds the value, in ``spec.config.value``, so never
      commit one with a real value. A Secret can have an expiration date. Unlike other built-in resources, the
      platform's own Secrets can't be read by other accounts.

      - **Docs:** https://docs.smarter.sh/smarter-resources/smarter-secret.html
      - **App:** ``smarter.apps.core.secret``
      - **Broker:** ``smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker``
      - **Refers to:** nothing
      - **Referred to by:** WebsearchPlugin, ImageSearchPlugin, FileLibraryPlugin, ApiConnection, SqlConnection, User,
        LLMClient, LLMHost, MCPClient, Provider, Proxy, Vectorsearch

2. **Technical Reference: What each resource does.** App Builder can read further about any SAMKind at two levels. The documentation explains
   in plain language what the resource is for, when to use it and what its limits are. The Python sources provide
   implementation details: how the resource works, which other resources it needs, and what a valid manifest looks like.

**How it works**

Discovery happens in two steps, like using a library:

- **The catalogue.** :func:`index_text` generates a master list of kinds from :func:`docs_text`, each with its documentation page,
  together with a list of every skill and architecture decision record (ADR). ``ProjectContext.instructions()``, in
  ``context.py``, adds the result to the system prompt, the instructions that the LLM gets with every message so that App
  Builder always knows what is **available** to read, without necessarily having to read all of it.
- **The books.** While it plans, App Builder looks up what it needs with three tools, which :class:`ReferenceTools` provides:

  - ``smarter_app_search_references`` searches the references, with :func:`search`.
  - ``smarter_app_read_reference`` reads a page or a file, with :func:`read`.
  - ``smarter_app_example_manifests`` returns a complete example manifest of a kind, with :func:`example_manifests`.

For example, a person says: "My clinic misses calls at night. I want an assistant to answer them, but it must never give
medical advice." Following are the Python calls that App Builder would make to find the resources it needs to plan the app:

.. code-block:: python

   from smarter.apps.frontoffice.appbuilder.assistant import references

   # 1. Discovery: what can an app be built with? index_text() returns a list of every SAMKind, with a short description of each,
   #    and the documentation page of each. Smarter runs this step itself, and injects the list into the system
   #    prompt at runtime, so App Builder has it when it reads the person's message.
   catalogue = references.index_text()
   # - Guardrail: `docs/source/smarter-resources/smarter-guardrail.rst`. A rule that inspects the text between people, an LLM
   #   and its tools, and acts on what it finds.
   # - LLMClient: `docs/source/smarter-resources/smarter-llmclient.rst`. An AI application that people or programs talk to: ...
   # ... and so on, for every kind

   # 2. App Builder chooses LLMClient for the assistant, and reads its docs page. read() returns long files in chunks, of at
   #    most 40,000 characters each. The note gives the line number at which the next part starts.
   page, note = references.read("docs/source/smarter-resources/smarter-llmclient.rst")

   # 3. "It must never give medical advice." Smarter's documentation has nothing about clinics, but the LLM knows from its
   #    general knowledge that medical advice is a kind of regulated advice, like legal and financial advice. It searches
   #    for that term. search() ranks the pages by how often they contain the words of the query. The Guardrail page is
   #    first, because it lists Smarter's built-in guardrails, one of which is regulated_advice_output.
   matches = references.search("regulated advice", "docs/source/smarter-resources")
   matches[0].path  # "docs/source/smarter-resources/smarter-guardrail.rst"
   matches[0].line  # "* - ``regulated_advice_output``"

   # 4. App Builder reads the Guardrail page, to learn what a Guardrail does and how to add one to the app. The page says that
   #    regulated_advice_output only flags a reply for review, so the clinic needs a Guardrail of its own, which blocks the reply.
   page, note = references.read(matches[0].path)

   # 5. Now it knows which resources the app needs. It gets an example of each, from which to write the app's manifests.
   manifests, unknown_kinds = references.example_manifests(["LLMClient", "Guardrail"])
   # apiVersion: smarter.sh/v1
   # kind: LLMClient
   # ...

App Builder's LLM chooses steps 2 to 5 itself, based on what the person asks for. To search the documentation, the LLM
replies with the name of a tool, ``smarter_app_search_references``, and the search terms. Smarter runs
:func:`search` with the search terms, and sends the results back to the LLM, which then chooses its next step. The LLM uses
``smarter_app_read_reference`` in the same way to read a page, and ``smarter_app_example_manifests`` to get example manifests.

**What it can read**

:func:`search` covers all of these files at once, and ranks the results by how well they match. App Builder can read any of them,
in any order:

- **The documentation** (``docs/source/``), which explains each resource to people, and the ADRs in it, which say why Smarter
  works as it does.
- **The skills** (``skills/``) and ``CLAUDE.md``, which are Smarter's own instructions to AI agents.
- **The definition of the kinds**, ``SAMKinds``, in the ``smarter_types`` package. It says what each kind is for, and which
  others it refers to.
- **Smarter's source code** (``smarter/smarter/apps/``, ``common/`` and ``lib/``), which shows exactly how each resource works.

Assume that the LLM knows nothing about Smarter. App Builder learns about Smarter from two sources:

- **The system prompt**, into which :func:`index_text` injects the SAMKinds information.
- **Smarter's documentation, skills, SAMKinds definitions and source code**, which App Builder searches and reads with its tools.

The system prompt instructs App Builder to rely on Smarter's documentation, skills, SAMKinds definitions and source code for every
question about Smarter. The smarter-api Docker image contains all four of these, so they're always guaranteed to match the version of Smarter that is running.

Paths are relative to the root of Smarter's repository, e.g. ``docs/source/adr/054-app-storage.rst``. A path in the
``smarter_types`` package starts with the package's name, e.g. ``smarter_types/kinds/sam_kinds.py``.
"""

import inspect
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import smarter_types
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

TYPES_FOLDER = "smarter_types"
"""The installed smarter-types package, whose ``kinds`` package is the authority on every kind of resource."""

SITE_PACKAGES: Path = Path(inspect.getfile(smarter_types)).parent.parent
"""The directory that contains the installed ``smarter_types`` package.

``smarter_types`` holds ``SAMKinds``, the definition of every kind of resource that App Builder can plan with. It is a
package of its own, outside Smarter's source code, so App Builder needs its location to read it. No other package in this
directory can be read: see ``CODE_FOLDERS``.
"""

CODE_FOLDERS: dict[str, Path] = {
    "smarter/smarter/apps": HOME,
    "smarter/smarter/common": HOME,
    "smarter/smarter/lib": HOME,
    TYPES_FOLDER: SITE_PACKAGES,
}
"""The folders of Python code that may be read, each with the directory in the image that contains it.

Their contents are public, in the repositories of Smarter and of smarter-types.
"""

DOCS_FOLDER = "docs/source"
"""The directory of the documentation's source."""

ADR_FOLDER = "docs/source/adr"
"""The directory of the architecture decision records."""

SKILLS_FOLDER = "skills"
"""The directory of the Agent Skills, both in Smarter's repository and in a project."""

GUIDANCE_PATH = "CLAUDE.md"
"""The path of the instructions that every AI agent reads, both in Smarter's repository and in a project."""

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
    """
    Raised when App Builder asks for a file or folder that it cannot read.

    Either the path does not exist, or it is outside the folders that App Builder may read, or it is not a text file. The LLM
    receives the message, which explains the problem.
    """


@dataclass(frozen=True)
class ReferenceMatch:
    """
    A file that matches a search, with its most relevant line.

    The LLM decides from ``path`` and ``line`` whether the file is worth reading. ``score`` determines the order of the matches.
    """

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
    # any path that isn't in one of the code folders is in the reference folder.
    home = REFERENCE_FOLDER
    allowed = REFERENCE_FOLDER
    for folder, folder_home in CODE_FOLDERS.items():
        if clean == folder or clean.startswith(f"{folder}/"):
            home = folder_home
            allowed = folder_home / folder
    filespec = (home / clean).resolve()
    # resolve() has expanded ".." and symbolic links, so this rejects any path that escapes the allowed folder.
    is_inside = filespec.is_relative_to(allowed.resolve())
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
        folders = [GUIDANCE_PATH, SKILLS_FOLDER, DOCS_FOLDER, *CODE_FOLDERS]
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

    :returns: The site's URL, an example of a link, and the documentation page and description of each kind.
    """
    site = str(smarter_settings.platform_branding_docs_url).rstrip("/")
    pages = []
    for kind in SAMKinds:
        # App Builder writes new manifests, so it learns of the kinds that replace the deprecated ones.
        if kind.deprecation is None:
            pages.append(f"- {kind.value}: `{kind.docs_source}`. {kind.summary}")
    return (
        f"The documentation site, {site}/, is built from `{DOCS_FOLDER}/`, so search and read the pages there. To show the "
        f"person one, link to it: `{DOCS_FOLDER}/smarter-resources/smarter-database.rst` is "
        f"{site}/smarter-resources/smarter-database.html. Link only to a page whose file you found. The site also has a "
        "search box, for a person who wants to look around.\n\nEvery kind of resource has a page. Read it before you write "
        "your first manifest of the kind:\n\n"
        + "\n".join(pages)
        + f"\n\n`{TYPES_FOLDER}/kinds/sam_kinds.py` defines the kinds. It says what each is for, and which others it refers "
        f"to. `{TYPES_FOLDER}/kinds/apply_order.py` says in what order to apply them, and why."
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
    code_folders = ", ".join(f"`{folder}/`" for folder in CODE_FOLDERS)
    parts = [
        "## Smarter's own guidance, which you defer to",
        "These files are Smarter's own, of the version that runs here. Your tools read and search them, with the rest of "
        f"the documentation in `docs/source/`, Smarter's {GUIDANCE_PATH}, and the source code in "
        f"{code_folders}. What they say about Smarter's resources, their design "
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
    """
    The three tools with which App Builder looks up what Smarter's resources do.

    - :meth:`search` runs ``smarter_app_search_references``, which finds the files about a subject.
    - :meth:`read` runs ``smarter_app_read_reference``, which returns the text of a file.
    - :meth:`examples` runs ``smarter_app_example_manifests``, which returns a complete manifest of each kind.

    Each method calls the function of this module that does the work, and converts its outcome into a result for the LLM.
    """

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
