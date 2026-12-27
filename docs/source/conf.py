# pylint: disable=C0413,C0411
"""
Configuration file for the Sphinx documentation builder.

For the full list of built-in configuration values, see the documentation:
https://www.sphinx-doc.org/en/master/usage/configuration.html
"""

import builtins
import importlib
import logging
import os
import subprocess
import sys
from datetime import datetime

HERE = os.path.abspath(os.path.dirname(__file__))
SMARTER_ROOT = os.path.abspath(os.path.join(HERE, "../../smarter"))
REPO_ROOT = os.path.abspath(os.path.join(SMARTER_ROOT, "../"))
sys.path.insert(0, SMARTER_ROOT)

import django
import django.conf
from dotenv import load_dotenv

from smarter.common.conf import smarter_settings
from smarter.common.const import AUTHOR
from smarter.common.exceptions import SmarterConfigurationError

# Load environment variables from .env file. This is necessary for the
# sphinx_contributors extension to access the GitHub token and fetch contributor information.
env_path = os.path.join(REPO_ROOT, ".env")
load_dotenv(env_path)

###############################################################################
# Smarter setup
###############################################################################
if not smarter_settings.environment:
    # shouldn't ever happen, but just in case.
    raise SmarterConfigurationError("The 'smarter_settings.environment' variable is not set.")

###############################################################################
# Django setup
###############################################################################
os.environ["DJANGO_SETTINGS_MODULE"] = "smarter.settings.local"
contributors_github_token = os.environ.get("GITHUB_TOKEN")

django.setup()

# django.setup() applies Smarter's LOGGING, which sets the root logger to the
# app's log level (often DEBUG locally). Third-party loggers inherit it, so
# urllib3 would log every GitHub API request that sphinx_contributors makes.
# Sphinx's own logger does not propagate to root, so build output is unaffected.
logging.getLogger().setLevel(logging.WARNING)
for _noisy_logger in ("urllib3", "requests_cache", "github"):
    logging.getLogger(_noisy_logger).setLevel(logging.WARNING)

# Import every host's urlconf now, in the main process. sphinx-build -j forks its workers
# (sphinx.util.parallel), and each worker that imported the urlconfs itself would log their
# "<app> API is READY" lines again, once per worker. Forked workers inherit them loaded.
importlib.import_module(django.conf.settings.ROOT_HOSTCONF)

import sphinx_sitemap

###############################################################################
# Patch the get_field_type function in sphinxcontrib_django to be more robust
# and return "Unknown" instead of raising an exception when it encounters
# an issue.
###############################################################################
from django.db.models import Model
from pygments.lexer import inherit

# typeshed's Pygments stubs declare only JsxLexer in pygments.lexers.jsx; TsxLexer is there at runtime.
from pygments.lexers.jsx import TsxLexer  # pyright: ignore[reportAttributeAccessIssue]
from pygments.token import Keyword, Operator, Punctuation, Text, Whitespace
from sphinx.addnodes import pending_xref
from sphinx.domains.python import PythonDomain
from sphinx.errors import SphinxParallelError
from sphinx.util import logging as sphinx_logging
from sphinx.util.parallel import ParallelTasks
from sphinxcontrib_django import docstrings as django_docstrings
from sphinxcontrib_django.docstrings import classes, field_utils

# Import the guardrail services' Pydantic contracts before sphinx_autodoc_typehints resolves
# pydantic's type-checking-only imports, after which pydantic cannot build their models.
import smarter.apps.backoffice.guardrail.services  # noqa: E402,F401  # pylint: disable=wrong-import-position,unused-import


def safe_get_field_type(field, include_role=True):
    """A safe wrapper around the original get_field_type function that returns.

    "Unknown" if any exception occurs.
    """

    try:
        rel = getattr(field, "remote_field", None)
        to = getattr(rel, "model", None) if rel else None
        if to is None:
            return "Unknown"
        return field_utils.get_field_type(field, include_role=include_role)
    # pylint: disable=broad-except
    except Exception:
        return "Unknown"


# patch BOTH
field_utils.get_field_type = safe_get_field_type
classes.get_field_type = safe_get_field_type

# Sphinx 9.2 documents a module-level TypeVar or NewType that has a docstring (e.g. ModelT in
# smarter.apps.core.manifest.broker.abstract_broker_class.types) as a class, and sphinxcontrib_django then
# calls issubclass() on it, which raises TypeError and stops the build. Let it improve only the
# docstrings of real classes. Its handler looks the function up in its own package's namespace.
_original_improve_class_docstring = classes.improve_class_docstring


def safe_improve_class_docstring(app, cls, lines):
    """
    Improve a class's docstring as sphinxcontrib_django does, skipping what it can't handle.

    It can't handle an object that isn't a class, or Django's own ``Model``, which has no ``_meta``.

    :param app: The Sphinx application.
    :param cls: The object that autodoc documents as a class, perhaps a TypeVar or NewType.
    :param lines: The docstring's lines, which sphinxcontrib_django changes in place.
    """
    if not isinstance(cls, type) or cls is Model:
        return
    _original_improve_class_docstring(app, cls, lines)


django_docstrings.improve_class_docstring = safe_improve_class_docstring

# Sphinx reads and writes pages in parallel worker processes. While it is still starting them,
# ParallelTasks.add_task() swallows the error of a worker that fails, and terminates the others. The
# build continues without their pages, warns thousands of times that these don't exist, and never shows
# the error. Stop the build with the error instead.
_original_join_one = ParallelTasks._join_one


def join_one_or_stop(self):
    """
    Collect one worker's result as Sphinx does, and stop the build if the worker failed.

    :returns: True if a worker had finished.
    :raises SystemExit: If a worker failed. ``add_task()`` catches only ``Exception``, so it can't swallow this.
    """
    try:
        return _original_join_one(self)
    except SphinxParallelError as e:
        self.terminate()
        raise SystemExit(f"A Sphinx worker failed: {e}\n{e.traceback}") from e


ParallelTasks._join_one = join_one_or_stop

project = "Smarter Documentation"

# pylint: disable=redefined-builtin
copyright = f"2023 - {datetime.now().year}"
author = AUTHOR

# The latest release's tag, e.g. v0.36.25 or v0.36.25-alpha.2, which the landing page shows. It is only
# there: in html_title, a new version makes Sphinx rewrite every page's HTML, and the publish upload
# every page; as Sphinx's ``release``, or in rst_epilog, it makes Sphinx re-read every page, which takes
# longer still.
smarter_full_release = subprocess.check_output(["git", "describe", "--tags", "--abbrev=0"], text=True).strip()


try:
    commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"]).decode("utf-8").strip()
# pylint: disable=broad-except
except Exception:
    commit = None


###############################################################################
# Example manifests
#
# The example SAM manifests that the platform loads at initialization live in
# their own community repository, smarter-sh/example-manifests, not in this
# one. Pages show them with ``.. literalinclude:: /_example-manifests/<path>``,
# so make a shallow clone of that repository into docs/source/_example-manifests/
# (git-ignored, and excluded from the build's own sources). An existing clone
# is updated when possible and otherwise used as it is. If the clone fails,
# e.g. offline, log a warning and carry on: those includes then warn, but the
# rest of the build is unaffected.
###############################################################################
EXAMPLE_MANIFESTS_REPOSITORY_URL = "https://github.com/smarter-sh/example-manifests"
EXAMPLE_MANIFESTS_DIR = os.path.join(HERE, "_example-manifests")


def warn_if_example_manifests_are_modified():
    """
    Warn when the clone of smarter-sh/example-manifests has local changes, which the docs would show.

    The clone is only a copy to include from, so a change in it, e.g. a stash popped with conflicts,
    is a mistake: its files are shown as they are, conflict markers included, and ``git pull`` can't
    update it. Unmerged files get a warning of their own.
    """
    status = subprocess.run(
        ["git", "-C", EXAMPLE_MANIFESTS_DIR, "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [line for line in status.stdout.splitlines() if line.strip()]
    if not lines:
        return
    logger = sphinx_logging.getLogger(__name__)
    # porcelain's unmerged states: both sides changed (UU, AA, DD), or one side and a deletion.
    unmerged = [line[3:] for line in lines if line[:2] in ("UU", "AA", "DD", "AU", "UA", "DU", "UD")]
    if unmerged:
        logger.warning(
            "docs.conf.warn_if_example_manifests_are_modified() %s has unresolved merge conflicts, so the docs "
            "show their conflict markers: %s. Delete the clone, and the next build makes a new one.",
            EXAMPLE_MANIFESTS_DIR,
            ", ".join(unmerged),
        )
    else:
        logger.warning(
            "docs.conf.warn_if_example_manifests_are_modified() %s has local changes, which the docs show "
            "instead of smarter-sh/example-manifests: %s. Delete the clone, and the next build makes a new one.",
            EXAMPLE_MANIFESTS_DIR,
            ", ".join(line[3:] for line in lines),
        )


def clone_example_manifests():
    """Make or update the shallow clone of smarter-sh/example-manifests that the docs include from."""
    git_dir = os.path.join(EXAMPLE_MANIFESTS_DIR, ".git")
    try:
        if os.path.isdir(git_dir):
            subprocess.run(["git", "-C", EXAMPLE_MANIFESTS_DIR, "pull", "--ff-only", "--quiet"], check=False)
            warn_if_example_manifests_are_modified()
        elif not os.path.exists(EXAMPLE_MANIFESTS_DIR):
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "--quiet",
                    EXAMPLE_MANIFESTS_REPOSITORY_URL,
                    EXAMPLE_MANIFESTS_DIR,
                ],
                check=True,
            )
    # pylint: disable=broad-except
    except Exception as e:
        sphinx_logging.getLogger(__name__).warning(
            "docs.conf.clone_example_manifests() could not clone %s into %s: %s",
            EXAMPLE_MANIFESTS_REPOSITORY_URL,
            EXAMPLE_MANIFESTS_DIR,
            e,
        )


clone_example_manifests()


last_updated = datetime.now().strftime("%B-%Y")
html_extra_path = ["robots.txt", "llms.txt"]
# custom context variables to be used in Sphinx templates, presumably in
# the ./_templates/footer.html template override.
html_context = {
    # "commit": commit,
    "last_updated": last_updated,
    "branding_company_name": smarter_settings.platform_branding_corporate_name,
    "branding_smarter_product_name": smarter_settings.platform_branding_product_name,
    "smarter_project_web_site_url": str(smarter_settings.platform_branding_marketing_site_url).rstrip("/"),
    "smarter_organization_web_site_url": str(smarter_settings.platform_branding_contact_url).rstrip("/"),
}
# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    "sphinx.ext.autodoc",
    "sphinxcontrib_django",
    "sphinx.ext.viewcode",
    "sphinx_contributors",
    "sphinx_copybutton",
    "sphinx_design",
    "sphinx.ext.todo",
    "sphinx.ext.intersphinx",
    # napoleon must load before sphinx_autodoc_typehints, which otherwise parses
    # NumPy/Google sections as raw reST and reports "Unexpected indentation".
    "sphinx.ext.napoleon",
    "sphinx_autodoc_typehints",
    "sphinxcontrib.autodoc_pydantic",
    "sphinx_rtd_theme",
    "sphinx_sitemap",
    "sphinx_reredirects",
]

###############################################################################
# Redirects from pages that moved
#
# sphinx_reredirects writes a small HTML page at each old URL that redirects to
# the new one, so that links from the web console, smarter.sh, the SDKs' docs and
# search engines keep working. Each entry is an old docname and its new docname;
# a folder's entry covers every page under it.
###############################################################################
SYSTEM_ADMINISTRATION = "smarter-platform/system-administration"
MOVED_PAGES = {
    "smarter-platform/smarter-web-console": SYSTEM_ADMINISTRATION + "/tools/smarter-web-console",
    "smarter-platform/django-admin": SYSTEM_ADMINISTRATION + "/tools/django-admin",
    "smarter-platform/cli": SYSTEM_ADMINISTRATION + "/tools/cli",
    "smarter-platform/mcpserver": SYSTEM_ADMINISTRATION + "/tools/mcpserver",
    "smarter-platform/account-management": SYSTEM_ADMINISTRATION + "/accounts-and-access/account-management",
    "smarter-platform/user-management": SYSTEM_ADMINISTRATION + "/accounts-and-access/user-management",
    "smarter-platform/api-keys": SYSTEM_ADMINISTRATION + "/accounts-and-access/api-keys",
    "smarter-platform/adding-an-llm-provider": SYSTEM_ADMINISTRATION
    + "/llm-providers-and-extensions/adding-an-llm-provider",
    "smarter-platform/extensions": SYSTEM_ADMINISTRATION + "/llm-providers-and-extensions/extensions",
    "smarter-platform/cost-accounting": SYSTEM_ADMINISTRATION + "/costs-and-auditing/cost-accounting",
    "smarter-platform/smarter-journal": SYSTEM_ADMINISTRATION + "/costs-and-auditing/smarter-journal",
    "smarter-platform/security": SYSTEM_ADMINISTRATION + "/security",
    "smarter-platform/security-faq": SYSTEM_ADMINISTRATION + "/security/security-faq",
    "smarter-platform/updates": SYSTEM_ADMINISTRATION + "/operations/updates",
    "smarter-platform/backup-and-restore": SYSTEM_ADMINISTRATION + "/operations/backup-and-restore",
    "smarter-platform/troubleshooting": "smarter-platform/trouble-shooting",
    "smarter-framework/smarter-python": "smarter-framework/smarter-sdks/smarter-python",
    "smarter-framework/smarter-nodejs": "smarter-framework/smarter-sdks/smarter-nodejs",
    "smarter-framework/smarter-golang": "smarter-framework/smarter-sdks/smarter-golang",
    "smarter-framework/smarter-wordpress": "smarter-framework/smarter-integrations/smarter-wordpress",
    "smarter-framework/smarter-drupal": "smarter-framework/smarter-integrations/smarter-drupal",
    "smarter-framework/smarter-shopify": "smarter-framework/smarter-integrations/smarter-shopify",
    "smarter-framework/smarter-gtm": "smarter-framework/smarter-integrations/smarter-gtm",
    "smarter-framework/smarter-docs-sites": "smarter-framework/smarter-integrations/smarter-docs-sites",
    "smarter-framework/developer-reference/lib/django/signals": "smarter-framework/django-signals",
    "smarter-framework/guides/developer-setup": "smarter-platform/installation/developer-installation",
}


def moved_page_redirects(moved_pages: dict[str, str]) -> dict[str, str]:
    """
    Return sphinx_reredirects' ``redirects``: each old docname, and the URL of its new page.

    A moved page's folder of the same name moved with it, so each page in the new folder also gets
    a redirect from its old docname. Each URL is relative to the old page's own URL.

    :param moved_pages: Each old docname and its new docname.
    :returns: Each old docname and its relative URL.
    """
    pairs = []
    for old_docname, new_docname in moved_pages.items():
        pairs.append((old_docname, new_docname))
        new_folder = os.path.join(HERE, new_docname)
        if not os.path.isdir(new_folder):
            continue
        for folder, _subfolders, filenames in os.walk(new_folder):
            for filename in filenames:
                if not filename.endswith(".rst"):
                    continue
                path = os.path.join(folder, filename)
                relative = os.path.relpath(path, new_folder)[: -len(".rst")]
                pairs.append((old_docname + "/" + relative, new_docname + "/" + relative))
    result = {}
    for old_docname, new_docname in pairs:
        old_folder = os.path.dirname(old_docname)
        url = os.path.relpath(new_docname, old_folder) + ".html"
        result[old_docname] = url
    return result


redirects = moved_page_redirects(MOVED_PAGES)

templates_path = ["_templates"]
# sphinx_autodoc_typehints cannot resolve some type hints that third party packages, e.g.
# asgiref and pydantic, import only for type checking. These are harmless.
# forward_reference: an annotation that names a type imported only for type checking, such as
# django-stubs' _AnyUser, or AbstractBroker in the wrapper that memoized_dependencies returns,
# which is resolved in the decorated method's module. The signature shows the name as written.
suppress_warnings = ["sphinx_autodoc_typehints.guarded_import", "sphinx_autodoc_typehints.forward_reference"]
# _example-manifests is the clone of smarter-sh/example-manifests (see above), read only by literalinclude.
exclude_patterns = ["_example-manifests"]
django_settings = "smarter.settings.prod"
todo_include_todos = True
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "django": ("https://docs.djangoproject.com/en/5.2/", "https://docs.djangoproject.com/en/5.2/_objects/"),
    "cache_results": ("https://docs.cache-results.smarter.sh/", None),
    "smarter_python": ("https://docs.smarter-python.smarter.sh/", None),
    "smarter_types": ("https://docs.smarter-types.smarter.sh/", None),
}
html_title = project
html_theme = "sphinx_rtd_theme"
html_static_path = ["_static"]
html_theme_options = {
    # each page's sidebar opens only the section that the page is in. With False, Sphinx builds the
    # whole site's sidebar again for every page, which took most of the time of a full build.
    "collapse_navigation": True,
    "navigation_depth": 5,
}
html_static_path = ["_static"]
html_css_files = [
    "custom.css",
]
# ranks the pages about a subject above the Python objects that are named after it.
# The path is absolute because Sphinx opens it relative to the directory that the build runs in.
html_search_scorer = os.path.join(HERE, "_static", "search-scorer.js")
autodoc_mock_imports = [
    "taggit",
    "cryptography.fernet",
    "django.conf",
    "django.contrib.auth.models",
    "django.core.validators",
    "django.core.handlers.wsgi",
    "django.db",
    "django.template.loader",
    "django.utils",
]
autodoc_type_aliases = {
    "pydantic.types.JsonValue": "JsonValue",
    "JsonValue": "JsonValue",
}
# Smarter has no PEP 484 type comments. With this on, documenting an attribute
# of a Pydantic model, e.g. ListViewPagination.model_config, makes autodoc parse
# pydantic/main.py and write its annotations, as strings, into
# BaseModel.__annotations__, which Pydantic keeps empty. Every model with
# extra="allow" that's defined afterwards then fails to import with
# "The type annotation for `__pydantic_extra__` must be `dict[str, ...]`".
autodoc_use_type_comments = False

# sitemap settings. The docs are always published to the project's own docs
# site, whatever platform the build's environment configures: a ROOT_DOMAIN
# in the builder's shell (which overrides .env) must not change the sitemap's
# urls, or the canonical links of every page.
html_baseurl = str(smarter_settings.platform_branding_docs_url).rstrip("/") + "/"
sitemap_url_scheme = "{link}"
sitemap_filename = "sitemap.xml"


###############################################################################
# Resolve builtin names in docstring fields, e.g. "sender (type)" or
# ":rtype: type[Foo]", to the Python builtin. Sphinx resolves these fields with
# a fuzzy search that matches any documented attribute ending in the same name,
# e.g. DNSRecord.type, and links there, or warns "more than one target found".
# Dropping refspecific makes Sphinx look for the exact name, which falls through
# to intersphinx.
###############################################################################
def resolve_builtins_exactly(app, doctree):  # pylint: disable=unused-argument
    """Make Python domain references to builtin names exact rather than fuzzy."""
    for node in doctree.findall(pending_xref):
        if node.get("refdomain") == "py" and node.get("reftarget") in vars(builtins):
            node.attributes.pop("refspecific", None)


###############################################################################
# Platform packages re-export their models, e.g.
# smarter.apps.frontoffice.llmclient.models.LLMClient, so the fuzzy search behind docstring
# type fields finds the same object under several names, warns "more than one
# target found", and links to either. Of a re-exported object's matches, keep
# the module that defines it. Fully qualified references are left alone. The
# smarter-python SDK's objects are on its own site, through intersphinx.
###############################################################################
def defining_name(names: list[str]) -> str | None:
    """Of several names of one platform object, the one in the module that defines it."""
    objects = []
    for name in names:
        module_name, _, attr = name.rpartition(".")
        try:
            objects.append(getattr(importlib.import_module(module_name), attr))
        # pylint: disable=broad-except
        except Exception:
            return None
    if any(obj is not objects[0] for obj in objects):
        return None
    module_name = getattr(objects[0], "__module__", None)
    return next((name for name in names if name.rpartition(".")[0] == module_name), None)


def disambiguate_reexports(find_obj):
    """Wrap PythonDomain.find_obj to narrow ambiguous matches; see the comment above."""

    def wrapper(
        self, env, modname, classname, name, type, searchmode=0
    ):  # pylint: disable=too-many-arguments,too-many-positional-arguments,redefined-builtin
        matches = find_obj(self, env, modname, classname, name, type, searchmode)
        if searchmode != 1 or len(matches) < 2:
            return matches
        defining = defining_name([match[0] for match in matches])
        if defining:
            matches = [match for match in matches if match[0] == defining]
        return matches

    return wrapper


PythonDomain.find_obj = disambiguate_reexports(PythonDomain.find_obj)


###############################################################################
# sphinxcontrib_django appends the pretty-printed value of every dict, list,
# tuple or set module constant to its docstring as a JavaScript code block,
# ignoring ":meta hide-value:". Remove that block when the constant asks for
# its value to be hidden, e.g. a dict of compiled regular expressions, whose
# value Pygments cannot lex and which leaks function memory addresses.
###############################################################################
def honor_hide_value(app, what, name, obj, options, lines):  # pylint: disable=unused-argument,too-many-arguments
    """Drop sphinxcontrib_django's value block from data marked ``:meta hide-value:``."""
    if what == "data" and ":meta hide-value:" in lines and ".. code-block:: JavaScript" in lines:
        del lines[lines.index(".. code-block:: JavaScript") :]


###############################################################################
# Pygments' TSX lexer reads a generic type argument, e.g.
# useState<Editor | null> or useRef<string[]>, as a JSX tag, and fails on the
# "|" or "[". It also fails on non-ASCII JSX text, e.g. "Loading…". Sphinx then
# warns that the literalincluded React components fail to highlight. A "<"
# directly after a name opens a type argument: Prettier puts a space before a
# JSX tag and around a less-than operator.
###############################################################################
class SmarterTsxLexer(TsxLexer):
    """Pygments' TSX lexer, plus generic type arguments and non-ASCII JSX text."""

    tokens = {
        "root": [
            (r"(?<=[\w$])<", Punctuation, "type-arguments"),
            inherit,
            (r"[^\x00-\x7f]+", Text),
        ],
        "type-arguments": [
            (r"<", Punctuation, "#push"),
            (r">", Punctuation, "#pop"),
            (r"=>", Operator),
            (r"\s+", Whitespace),
            (r"[\w$.]+", Keyword.Type),
            (r"[^\w\s$<>=]+|=", Punctuation),
        ],
    }


###############################################################################
# Sphinx reads sources in forked worker processes (-j auto), and
# sphinx_contributors calls the GitHub API while it reads contributors.rst. On
# macOS a network call in a child forked from a multi-threaded process crashes
# it (SIGSEGV in CoreFoundation), Sphinx silently drops the documents of every
# worker, and the build fails with "Sphinx is unable to load the master
# document". Read the pages that call the network in the main process, before
# the workers are forked, and hand them back to the builder afterwards so that
# they are still written.
###############################################################################
NETWORK_DOCNAMES = ("contributors",)
_docnames_read_before_fork = []


def read_network_docs_before_fork(app, env, docnames):
    """Read the pages that call the network in the main process, and remove them from ``docnames``."""
    _docnames_read_before_fork.clear()
    for docname in NETWORK_DOCNAMES:
        if docname in docnames:
            docnames.remove(docname)
            app.events.emit("env-purge-doc", env, docname)
            env.clear_doc(docname)
            app.builder.read_doc(docname)
            _docnames_read_before_fork.append(docname)


def return_network_docs(app, env):  # pylint: disable=unused-argument
    """Return the pages read before the fork, so that the builder writes them."""
    return list(_docnames_read_before_fork)


###############################################################################
# The landing page's title shows the full version, e.g. 0.46.18, as the
# |smarter-version| substitution: the release tag without its "v", as Python
# packages write their versions (PEP 440). It is defined for that one page, not in
# rst_epilog, so that a new release makes Sphinx re-read only the landing page
# rather than every page. Its source doesn't change from release to release, so
# the incremental build is told to re-read it whenever the tag does.
###############################################################################
LANDING_DOCNAME = "index"
LANDING_VERSION = smarter_full_release.removeprefix("v")


def define_landing_page_version(app, docname, source):  # pylint: disable=unused-argument
    """Define the ``|smarter-version|`` substitution in the landing page's source."""
    if docname == LANDING_DOCNAME:
        source[0] += f"\n\n.. |smarter-version| replace:: {LANDING_VERSION}\n"


def reread_landing_page_on_new_release(app, env, added, changed, removed):  # pylint: disable=unused-argument
    """Return the landing page as outdated when the version differs from the one it was read with."""
    if getattr(env, "smarter_landing_release", None) == LANDING_VERSION:
        return []
    env.smarter_landing_release = LANDING_VERSION
    return [LANDING_DOCNAME]


###############################################################################
# sphinx_sitemap adds a page to the sitemap when the build writes it (the
# html-page-context event). The publish workflow restores the previous build
# and rebuilds incrementally, so the sitemap listed only the pages that changed,
# a few dozen of more than a thousand, and search engines found only those.
# Before sphinx_sitemap writes the file, queue every other page of the site,
# with sphinx_sitemap's own function, so that its urls, excludes and lastmod
# are the same as for a page written in this build.
###############################################################################
def complete_sitemap(app, exception):
    """Add the pages that this build didn't write to sphinx_sitemap's queue."""
    links = getattr(app.env.app, "sitemap_links", None)
    if exception or links is None or app.builder.format != "html":
        return
    written = []
    while not links.empty():
        written.append(links.get_nowait())
    for item in written:
        links.put(item)
    written_pages = {link for link, _ in written}
    suffix = app.builder.config.html_file_suffix or ".html"
    for docname in sorted(app.env.found_docs):
        if docname + suffix not in written_pages:
            sphinx_sitemap.add_html_link(app, docname, None, None, None)


def setup(app):
    """Register this configuration's Sphinx event handlers."""
    # sphinx_sitemap writes the sitemap at the default priority, 500.
    app.connect("build-finished", complete_sitemap, priority=400)
    app.connect("source-read", define_landing_page_version)
    app.connect("env-get-outdated", reread_landing_page_on_new_release)
    app.connect("doctree-read", resolve_builtins_exactly)
    # sphinxcontrib_django's handler runs at the default priority, 500.
    app.connect("autodoc-process-docstring", honor_hide_value, priority=600)
    app.add_lexer("tsx", SmarterTsxLexer)
    app.connect("env-before-read-docs", read_network_docs_before_fork)
    app.connect("env-updated", return_network_docs)
