"""
Condense a long SQL file to the statements that describe the database.

Most of a database dump consists of rows. The definitions that an LLM needs in order to work with the database, those of
its tables, columns, keys, views and procedures, are a small fraction of the file, and may follow megabytes of rows.
:func:`without_rows` therefore keeps every other statement in full, but only the first few lines of each table's rows,
as a sample of the data that its columns contain.

It is applied only to a file that is too long to send to the LLM in one part
(:func:`~smarter.apps.backoffice.llmtool.attachments.text.plain_text`).
"""

import re
from collections.abc import Iterable, Iterator

INSERT = re.compile(r"^\s*(?:INSERT|REPLACE)\s+(?:IGNORE\s+)?INTO\s+(?P<table>[^\s(]+)", re.I)
"""Matches the start of an ``INSERT`` or ``REPLACE`` statement, and captures the name of its table."""

COPY = re.compile(r"^\s*COPY\s+(?P<table>[^\s(]+).*\bFROM\s+stdin\b", re.I)
"""Matches a PostgreSQL ``COPY ... FROM stdin`` statement, and captures the name of its table.

In a PostgreSQL dump, the statement is followed by the table's rows, one per line.
"""

COPY_END = "\\."
"""The line that terminates the rows of a ``COPY`` statement."""

SAMPLE_LINES = 3
"""The number of lines to keep of the statements that insert each table's rows.

The count includes the line on which a statement begins.
"""

SAMPLE_CHARACTERS = 500
"""The maximum length, in characters, of each sample line.

The limit is necessary because a dump may contain all of a table's rows on a single line.
"""


def shortened_row(line: str) -> str:
    """
    Truncate a line of rows to :data:`SAMPLE_CHARACTERS`.

    :param line: The line.
    :returns: The line, or its beginning followed by an ellipsis if it is too long.
    """
    if len(line) <= SAMPLE_CHARACTERS:
        return line
    return f"{line[:SAMPLE_CHARACTERS]} ..."


def without_rows(lines: Iterable[str]) -> Iterator[str]:
    """
    Yield the lines of a SQL file, omitting all but a sample of each table's rows.

    :param lines: The file's lines.
    :yields: The remaining lines. Where rows are omitted, a SQL comment that says so follows the table's sample.
    """
    seen: dict[str, int] = {}
    # the table whose rows are being read, or empty within any other statement.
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
        # an INSERT statement ends at a line that ends with a semicolon, and the rows of a COPY at the COPY_END line.
        ended = line.strip() == COPY_END if in_copy else line.rstrip().endswith(";")
        if ended:
            table = ""
            in_copy = False


__all__ = ["without_rows"]
