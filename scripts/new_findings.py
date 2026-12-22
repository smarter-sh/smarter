"""Compare a linter's findings in the working tree with those at a base commit.

Smarter has a backlog of pyright errors and of functions that are too complex, so a hook that
checked whole files would fail on findings that nobody's change made. The ratchet hooks run their
tool twice, on the changed files as they are in the working tree and as they were at a base commit
(default HEAD), and fail only on what the change adds. This module holds the git side that they
share: which files changed, where each of them was at the base, and exporting the base's files into
a temporary folder with ``git archive``. A file that a change moved is compared with the file it was
moved from, so that moving code to another folder doesn't make its old findings look new. Each hook matches its own findings without their lines,
because a change moves lines:

- ``pyright_new_errors.py``: an error by its file, rule and message.
- ``complexity_new_violations.py``: a function by its file and qualified name.

It uses only the standard library.
"""

import shutil
import subprocess  # nosec B404: runs git, with fixed arguments
import tarfile
from pathlib import Path


def git_executable() -> str:
    """
    The path of git, or its bare name when it isn't on PATH.

    :returns: The executable to run.
    """
    git = shutil.which("git")
    if git is None:
        return "git"
    return git


def changed_files(base: str, source_root: str = "") -> list[str]:
    """
    The Python files that differ from the base, or are new and not ignored.

    :param base: The commit to compare with.
    :param source_root: Only files under this folder, e.g. ``"smarter/"``. Default: every folder.
    :returns: Their paths, relative to the repository's root, sorted.
    """
    git = git_executable()
    diff = subprocess.run(  # nosec B603: fixed arguments
        [git, "diff", "--name-only", "--diff-filter=d", base], capture_output=True, text=True, check=True
    )
    untracked = subprocess.run(  # nosec B603: fixed arguments
        [git, "ls-files", "--others", "--exclude-standard"], capture_output=True, text=True, check=True
    )
    paths = diff.stdout.splitlines() + untracked.stdout.splitlines()
    files = []
    for path in sorted(set(paths)):
        if not path.startswith(source_root):
            continue
        if not path.endswith(".py"):
            continue
        files.append(path)
    return files


def renamed_files(base: str) -> dict[str, str]:
    """
    The files that the change moved, as git's rename detection finds them.

    ``git diff -M --name-status --diff-filter=R <base>`` prints one line per moved file, its fields
    separated by tabs: ``R<similarity>``, the path at the base, and the path in the working tree,
    e.g. ``R097  smarter/smarter/lib/drf/models.py  smarter/smarter/apps/core/drf/models.py``. Git sees a
    move only once the new file is tracked, so a move is found when its files are staged, as they
    are when pre-commit runs.

    ``-l0`` lifts git's rename limit, ``diff.renameLimit``. Above it, git skips the inexact pairings, so
    a moved file whose imports the move also changed would be reported as new, with every finding in it.
    A reorganization of the apps moved about 3,000 such files at once.

    :param base: The commit to compare with.
    :returns: The path at the base of each moved file, by its path in the working tree.
    """
    git = git_executable()
    diff = subprocess.run(  # nosec B603: fixed arguments
        [git, "diff", "-M", "-l0", "--name-status", "--diff-filter=R", base], capture_output=True, text=True, check=True
    )
    renamed = {}
    for line in diff.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            continue
        old_path = fields[1]
        new_path = fields[2]
        renamed[new_path] = old_path
    return renamed


def base_paths(base: str, files: list[str]) -> dict[str, str]:
    """
    Where each file was at the base: at the same path, or, for a file that the change moved, where it was moved from.

    A new file has nothing to compare with, and is left out.

    :param base: The commit to look in.
    :param files: The paths in the working tree, relative to the repository's root.
    :returns: The path at the base of each file that the base has, by its path in the working tree.
    """
    git = git_executable()
    renamed = renamed_files(base)
    found = {}
    for path in files:
        path_at_base = renamed.get(path, path)
        result = subprocess.run(  # nosec B603: fixed arguments
            [git, "cat-file", "-e", f"{base}:{path_at_base}"], capture_output=True, check=False
        )
        if result.returncode == 0:
            found[path] = path_at_base
    return found


def export_base(base: str, paths: list[str], destination: Path) -> None:
    """
    Export files or folders of the base into a folder, at the same relative paths, with ``git archive``.

    :param base: The commit to export.
    :param paths: The files or folders to export, relative to the repository's root. Each must
        exist at the base.
    :param destination: The folder to export into.
    """
    git = git_executable()
    archive_path = destination / "base.tar"
    with open(archive_path, "wb") as archive_file:
        subprocess.run(  # nosec B603: fixed arguments
            [git, "archive", base, "--", *paths], stdout=archive_file, check=True
        )
    with tarfile.open(archive_path) as archive:
        archive.extractall(destination, filter="data")
    archive_path.unlink()
