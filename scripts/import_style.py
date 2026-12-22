#!/usr/bin/env python3
"""Find, and fix, two import habits that Smarter's Python code avoids.

Usage, from the repository's root::

    python3 -I scripts/import_style.py smarter/smarter/apps/x/views.py ...       # report, exit 1 if any
    python3 -I scripts/import_style.py --fix smarter/smarter/apps/x/views.py ... # rewrite the files

1. **A module of the file's own package, imported by its full path.** In
   ``smarter/smarter/apps/backoffice/llmtool/plugin/file/drives/dropbox.py``,
   ``from smarter.apps.backoffice.llmtool.plugin.file.drives.base import CloudDrive`` becomes
   ``from .base import CloudDrive``. The full path hides that the two modules sit side by side, and isort
   sorts it in among the project's other imports instead of in the local section below them. A module of a
   folder below the file's own is imported the same way, e.g. ``from .drives.base import CloudDrive``.
   Imports of anything outside the file's own package keep their full paths: ``..`` is never written.

2. **A module imported twice**, as a module and again for names inside it, e.g.::

       from smarter.lib.django import waffle
       from smarter.lib.django.waffle import SmarterWaffleSwitches

   The fix keeps the import of the module, and turns each ``SmarterWaffleSwitches`` into
   ``waffle.SmarterWaffleSwitches``. The module stays because a call through it, e.g.
   ``waffle.switch_is_active(...)``, looks the function up when it runs: a test that patches
   ``smarter.lib.django.waffle.switch_is_active``, or ``<module>.waffle``, reaches it. A name imported on its
   own is bound when the module loads, so neither patch would reach that call.

A case the fix can't do safely is reported and left alone: an import with ``as``, or an import statement
with a comment inside it. Only Smarter's own modules (``smarter.*``) are
checked, only in packages (folders with an ``__init__.py``), and never in migrations.

It exits with 1 when it finds anything it didn't fix, 0 otherwise. With ``--fix`` it rewrites the files in
place; run isort and black afterwards, as the pre-commit hooks do.
"""

import argparse
import ast
import sys
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_ROOT = Path("smarter")
"""The folder that holds the top-level package, ``smarter``: module paths are relative to it."""
TOP_PACKAGE = "smarter"
"""Only imports of this package and its modules are checked."""


@dataclass
class Edit:
    """A replacement of the text between two positions of a file, by line (1-based) and column (0-based)."""

    line: int
    start: int
    end_line: int
    end: int
    text: str


@dataclass
class Findings:
    """What the checks found in one file: the edits that fix it, and the problems they can't fix."""

    edits: list[Edit] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def package_of(path: Path) -> str | None:
    """
    Return the dotted name of the package that a file belongs to, or None if its folder isn't a package.

    :param path: The file, relative to the repository's root, e.g. ``smarter/smarter/apps/x/views.py``.
    :returns: The package, e.g. ``smarter.apps.x``.
    """
    folder = path.parent
    if not (folder / "__init__.py").exists():
        return None
    relative = folder.relative_to(PACKAGE_ROOT)
    return ".".join(relative.parts)


def is_module(dotted: str) -> bool:
    """
    Return whether a dotted name is a module or package of the repository, not a name inside one.

    :param dotted: E.g. ``smarter.lib.django.waffle``.
    """
    path = PACKAGE_ROOT.joinpath(*dotted.split("."))
    if path.with_suffix(".py").exists():
        return True
    return (path / "__init__.py").exists()


def char_offset(lines: list[str], line_number: int, byte_offset: int) -> int:
    """
    Return the character position on a line of a position that ``ast`` gives in bytes.

    ``ast`` counts a node's column in bytes of UTF-8, so a line with a character such as "ｉ" (three
    bytes) before the node puts it further right than its index in the Python string.

    :param lines: The file's lines.
    :param line_number: The line, counted from 1.
    :param byte_offset: The column, in bytes, e.g. a node's ``col_offset``.
    """
    line = lines[line_number - 1]
    line_bytes = line.encode("utf-8")
    prefix = line_bytes[:byte_offset]
    return len(prefix.decode("utf-8"))


def own_package_edits(tree: ast.Module, lines: list[str], package: str) -> list[Edit]:
    """
    Return the edits that turn imports of the file's own package, by full path, into single-dot imports.

    :param tree: The file's syntax tree.
    :param lines: The file's lines.
    :param package: The file's package, e.g. ``smarter.apps.x``.
    """
    edits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or node.level != 0 or node.module is None:
            continue
        if node.module == package:
            relative = "."
        elif node.module.startswith(package + "."):
            relative = "." + node.module[len(package) + 1 :]
        else:
            continue
        line = lines[node.lineno - 1]
        column = char_offset(lines, node.lineno, node.col_offset)
        start = line.index(node.module, column)
        edits.append(Edit(node.lineno, start, node.lineno, start + len(node.module), relative))
    return edits


def comment_inside(node: ast.stmt, lines: list[str]) -> bool:
    """Return whether an import statement that spans several lines has a comment inside it."""
    end_line = node.end_lineno or node.lineno
    for number in range(node.lineno, end_line):
        if "#" in lines[number - 1]:
            return True
    return False


@dataclass
class DoubleImport:
    """A module that a file imports as a module, by one statement, and imports names from, by others."""

    module: str
    """The module, e.g. ``smarter.lib.django.waffle``."""
    module_import: ast.ImportFrom
    """The statement that imports the module object, e.g. ``from smarter.lib.django import waffle``."""
    name_imports: list[ast.ImportFrom]
    """The statements that import names from it, e.g. ``from smarter.lib.django.waffle import X``."""

    @property
    def bound_name(self) -> str:
        """The name that the module is bound to in the file, e.g. ``waffle``."""
        return self.module.rsplit(".", 1)[1]


def double_imports(tree: ast.Module) -> list[DoubleImport]:
    """
    Return every module of the repository that the file imports both as a module and for its names.

    Only the file's top-level imports count: an import inside a function binds its name in that function alone.
    """
    module_imports: dict[str, ast.ImportFrom] = {}
    name_imports: dict[str, list[ast.ImportFrom]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or node.level != 0 or node.module is None:
            continue
        if not node.module.startswith(TOP_PACKAGE):
            continue
        imports_a_name = False
        for alias in node.names:
            dotted = node.module + "." + alias.name
            if not is_module(dotted):
                imports_a_name = True
            elif alias.asname is None:
                module_imports[dotted] = node
        # An import of a package's submodules, e.g. "from x.tasks import queue", imports another module, not
        # the package's names again.
        if imports_a_name:
            name_imports.setdefault(node.module, []).append(node)
    found = []
    for module, module_import in module_imports.items():
        if module in name_imports:
            found.append(DoubleImport(module, module_import, name_imports[module]))
    return found


def replace_statement(node: ast.ImportFrom, text: str, lines: list[str]) -> Edit:
    """Return the edit that replaces a whole statement, its indentation included, by new text."""
    end_line = node.end_lineno or node.lineno
    if node.end_col_offset is None:
        end = len(lines[end_line - 1].rstrip("\n"))
    else:
        end = char_offset(lines, end_line, node.end_col_offset)
    return Edit(node.lineno, 0, end_line, end, text)


def names_of(node: ast.ImportFrom) -> list[str]:
    """Return the names that a statement imports, ``as`` aliases written out."""
    names = []
    for alias in node.names:
        if alias.asname is None:
            names.append(alias.name)
        else:
            names.append(f"{alias.name} as {alias.asname}")
    return names


def import_problem(double: DoubleImport, lines: list[str]) -> str | None:
    """Return why a double import can't be fixed by its statements alone, or None if it can."""
    statements = [double.module_import, *double.name_imports]
    for node in statements:
        if comment_inside(node, lines):
            return f"line {node.lineno}: a comment inside the import of {double.module}"
    for node in double.name_imports:
        for alias in node.names:
            if alias.asname is not None:
                return f"line {node.lineno}: an import with 'as' from {double.module}"
    return None


def keep_module_fix(double: DoubleImport, tree: ast.Module, lines: list[str]) -> Findings:
    """
    Return the edits that drop the import of names and use them through the module: ``x`` becomes ``logging.x``.

    :param double: The double import.
    :param tree: The file's syntax tree.
    :param lines: The file's lines.
    """
    findings = Findings()
    name = double.bound_name
    imported = set()
    for node in double.name_imports:
        imported.update(names_of(node))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in imported and isinstance(node.ctx, ast.Load):
            start = char_offset(lines, node.lineno, node.col_offset)
            findings.edits.append(Edit(node.lineno, start, node.lineno, start, f"{name}."))
    for node in double.name_imports:
        findings.edits.append(replace_statement(node, "", lines))
    return findings


def check(path: Path, source: str) -> Findings:
    """
    Return the edits that fix a file, and the problems that they can't.

    :param path: The file, relative to the repository's root.
    :param source: Its text.
    """
    findings = Findings()
    package = package_of(path)
    if package is None or "migrations" in path.parts:
        return findings
    # A file that runs as a script has no package at run time, so a relative import would fail in it.
    if '__name__ == "__main__"' in source:
        return findings
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    doubles = double_imports(tree)
    for double in doubles:
        problem = import_problem(double, lines)
        if problem is not None:
            findings.problems.append(problem)
            continue
        fixed = keep_module_fix(double, tree, lines)
        findings.edits.extend(fixed.edits)
        findings.problems.extend(fixed.problems)
        # One fix per round: two fixes may rewrite the same statement. fix_file checks the file again.
        if fixed.edits:
            return findings
    if not findings.edits:
        findings.edits.extend(own_package_edits(tree, lines, package))
    return findings


def apply(source: str, edits: list[Edit]) -> str:
    """
    Return a file's text with edits applied, from the last to the first so that positions stay valid.

    A statement replaced by nothing loses its line too.
    """
    lines = source.splitlines(keepends=True)
    ordered = sorted(edits, key=lambda edit: (edit.line, edit.start), reverse=True)
    for edit in ordered:
        before = lines[edit.line - 1][: edit.start]
        after = lines[edit.end_line - 1][edit.end :]
        replacement = before + edit.text + after
        if replacement.strip() == "" and edit.start == 0:
            replacement = ""
        lines[edit.line - 1 : edit.end_line] = [replacement]
    return "".join(lines)


def fix_file(path: Path, write: bool) -> tuple[bool, list[str]]:
    """
    Check one file, and rewrite it when ``write``, until nothing is left to fix.

    A file is checked again after each round, because the double imports' fixes move the lines that the
    own-package fixes point to.

    :returns: Whether it had anything to fix, and the problems that the fixes can't solve.
    """
    source = path.read_text(encoding="utf-8")
    original = source
    findings = check(path, source)
    while write and findings.edits:
        source = apply(source, findings.edits)
        findings = check(path, source)
    if write and source != original:
        path.write_text(source, encoding="utf-8")
    changed = source != original or bool(findings.edits)
    return changed, findings.problems


def main(argv: list[str]) -> int:
    """Check, or fix, the files named on the command line, and print what's wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fix", action="store_true", help="rewrite the files")
    parser.add_argument("files", nargs="*", type=Path)
    arguments = parser.parse_args(argv)
    failed = False
    for path in arguments.files:
        if path.suffix != ".py":
            continue
        changed, problems = fix_file(path, arguments.fix)
        if changed:
            failed = True
            print(f"{path}: {'fixed' if arguments.fix else 'needs'} its imports rewritten")
        for problem in problems:
            failed = True
            print(f"{path}: {problem}")
    if failed:
        return 1
    return 0


if __name__ == "__main__":
    # sys.argv is the list of command-line parameters that Python passes to this script:
    #
    #   sys.argv[0]     scripts/import_style.py
    #   sys.argv[1:]    --fix, if given, then the files to check
    #
    # sys.argv[1:] means "from item 1 to the end": the parameters, without the script's name.
    command_line_arguments = sys.argv[1:]
    sys.exit(main(command_line_arguments))
