"""
Shorten a long SQL file to what it says about a database.

A database's dump is mostly rows. What an LLM needs to work with the database, its tables, columns, keys, views and
procedures, is a small part of it, and may come after megabytes of rows. So a file that is too long to read at once
keeps every other statement, and only the first rows of each table, which show what its columns hold.
"""

import re
from collections.abc import Iterable, Iterator

INSERT = re.compile(r"^\s*(?:INSERT|REPLACE)\s+(?:IGNORE\s+)?INTO\s+(?P<table>[^\s(]+)", re.I)
"""The start of an INSERT statement, and the table that it fills."""

COPY = re.compile(r"^\s*COPY\s+(?P<table>[^\s(]+).*\bFROM\s+stdin\b", re.I)
"""The line after which a PostgreSQL dump writes a table's rows, one on each line."""

COPY_END = "\\."
"""The line that ends those rows."""

SAMPLE_LINES = 3
"""How many lines of each table's rows are kept."""

SAMPLE_CHARACTERS = 500
"""How much of a kept line of rows is kept: a dump may write a whole table on one line."""


def shortened_row(line: str) -> str:
    """
    Return a line of rows, cut to :data:`SAMPLE_CHARACTERS`.

    :param line: The line.
    :returns: Its beginning.
    """
    if len(line) <= SAMPLE_CHARACTERS:
        return line
    return f"{line[:SAMPLE_CHARACTERS]} ..."


def without_rows(lines: Iterable[str]) -> Iterator[str]:
    """
    Return a SQL file's lines with only the first rows of each table.

    :param lines: The file's lines.
    :returns: The lines. A comment after a table's first rows says that the others are left out.
    """
    seen: dict[str, int] = {}
    # the table whose rows the current lines hold, or empty for any other statement.
    table = ""
    in_copy = False
    for line in lines:
        if not table:
            copy = COPY.match(line)
            start = copy or INSERT.match(line)
            if start is None:
                yield line
                continue
            table = start.group("table")
            in_copy = copy is not None
        count = seen.get(table, 0) + 1
        seen[table] = count
        if count <= SAMPLE_LINES:
            yield shortened_row(line)
        elif count == SAMPLE_LINES + 1:
            yield f"-- [Smarter left out the other rows of {table}.]"
        # an INSERT ends with the line that ends with a semicolon, and a COPY's rows with a line of their own.
        ended = line.strip() == COPY_END if in_copy else line.rstrip().endswith(";")
        if ended:
            table = ""
            in_copy = False


__all__ = ["without_rows"]
