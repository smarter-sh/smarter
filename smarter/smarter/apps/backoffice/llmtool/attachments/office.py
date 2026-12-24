"""
The text of the office documents that a person attaches.

- **Word** (.docx): the paragraphs and tables, in their order.
- **Excel** (.xlsx, .xls): each sheet as comma-separated rows, with the values that its formulas last had.
- **PowerPoint** (.pptx): each slide's text, tables and speaker notes.
- **OpenDocument** (.odt, .ods, .odp), as LibreOffice and Google Docs save it: the paragraphs, and the tables' rows.

All but .xls are zip archives of XML files, and what an archive holds says which of them it is.
"""

import csv
import io
import zipfile
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

import xlrd
from defusedxml import ElementTree

from .const import ACCEPTED_KINDS, MAX_UNZIPPED_BYTES
from .exceptions import AttachmentError
from .text import joined

if TYPE_CHECKING:
    from pptx.shapes.base import BaseShape

CELL_SEPARATOR = " | "
"""What separates the cells of a table's row."""

OPEN_DOCUMENT_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
"""The XML namespace of an OpenDocument file's text, as ElementTree writes it before an element's name."""

OPEN_DOCUMENT_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
"""The XML namespace of its tables."""


def check_archive(archive: zipfile.ZipFile) -> None:
    """
    Refuse a zip archive that would fill the worker's memory: a small file can hold gigabytes of zeros.

    :param archive: The archive.
    :raises AttachmentError: If it holds more than :data:`~.const.MAX_UNZIPPED_BYTES`.
    """
    unzipped = 0
    for member in archive.infolist():
        unzipped += member.file_size
    if unzipped > MAX_UNZIPPED_BYTES:
        raise AttachmentError("The file is too large once it is unpacked.")


def table_row(cells: list[str]) -> str:
    """
    Return a table's row as a line.

    :param cells: The cells' text.
    :returns: The cells, separated by :data:`CELL_SEPARATOR`.
    """
    flat = [cell.replace("\n", " ").strip() for cell in cells]
    return CELL_SEPARATOR.join(flat)


def csv_line(values: list[object]) -> str:
    """
    Return a row of a sheet as comma-separated text.

    :param values: The row's values.
    :returns: The line, without the empty cells at its end.
    """
    cells = ["" if value is None else str(value) for value in values]
    while cells and not cells[-1]:
        cells.pop()
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(cells)
    return buffer.getvalue()


def word_lines(content: bytes) -> Iterator[str]:
    """
    Return the lines of a Word document.

    :param content: The file's bytes.
    :returns: Its paragraphs, and its tables' rows, in the document's order.
    """
    # pylint: disable=C0415
    # imported here, because the package takes long to load, and few processes ever read such a file.
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(io.BytesIO(content))
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            yield block.text
            continue
        if isinstance(block, Table):
            for row in block.rows:
                yield table_row([cell.text for cell in row.cells])


def excel_lines(content: bytes) -> Iterator[str]:
    """
    Return the lines of an Excel workbook.

    :param content: The file's bytes.
    :returns: Each sheet's name, and its rows that aren't empty.
    """
    # pylint: disable=C0415
    # imported here, because the package takes long to load, and few processes ever read such a file.
    from openpyxl import load_workbook

    # data_only: the value that a formula last had, rather than the formula.
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    for sheet in workbook.worksheets:
        yield f"[Sheet {sheet.title}]"
        for row in sheet.iter_rows(values_only=True):
            line = csv_line(list(row))
            if line:
                yield line


def old_excel_value(cell: xlrd.sheet.Cell, date_mode: int) -> object:
    """
    Return the value of an old Excel file's cell, which holds a date as a number of days.

    :param cell: The cell.
    :param date_mode: The day from which the workbook counts.
    :returns: The value.
    """
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate_as_datetime(float(cell.value), 1 if date_mode else 0)
        except (ValueError, OverflowError):
            return cell.value
    if cell.ctype == xlrd.XL_CELL_NUMBER and cell.value == int(cell.value):
        # the format stores every number with a fraction, e.g. 12.0.
        return int(cell.value)
    return cell.value


def old_excel_lines(content: bytes) -> Iterator[str]:
    """
    Return the lines of an Excel workbook of the format before 2007, .xls.

    :param content: The file's bytes.
    :returns: Each sheet's name, and its rows that aren't empty.
    """
    workbook = xlrd.open_workbook(file_contents=content)
    for sheet in workbook.sheets():
        yield f"[Sheet {sheet.name}]"
        for index in range(sheet.nrows):
            values = [old_excel_value(cell, workbook.datemode) for cell in sheet.row(index)]
            line = csv_line(values)
            if line:
                yield line


def shape_lines(shape: "BaseShape") -> Iterator[str]:
    """
    Return the lines of a shape on a slide.

    :param shape: A text box, a table, a group of shapes, or anything else.
    :returns: Its text, or its table's rows.
    """
    # only a group has shapes of its own.
    for inner in getattr(shape, "shapes", []):
        yield from shape_lines(inner)
    if shape.has_text_frame:
        yield from shape.text_frame.text.splitlines()  # type: ignore[attr-defined]
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:  # type: ignore[attr-defined]
            yield table_row([cell.text for cell in row.cells])


def powerpoint_lines(content: bytes) -> Iterator[str]:
    """
    Return the lines of a PowerPoint presentation.

    :param content: The file's bytes.
    :returns: Each slide's number, its text and tables, and its speaker notes.
    """
    # pylint: disable=C0415
    # imported here, because the package takes long to load, and few processes ever read such a file.
    from pptx import Presentation

    presentation = Presentation(io.BytesIO(content))
    for number, slide in enumerate(presentation.slides, start=1):
        yield f"[Slide {number}]"
        for shape in slide.shapes:
            yield from shape_lines(shape)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                yield f"[Notes of slide {number}]"
                yield from notes.splitlines()


def open_document_lines(content: bytes) -> Iterator[str]:
    """
    Return the lines of an OpenDocument file: a text, a spreadsheet or a presentation.

    :param content: The file's bytes.
    :returns: Its headings and paragraphs, and its tables' rows, in the document's order.
    """
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        xml = archive.read("content.xml")
    root = ElementTree.fromstring(xml)
    in_tables: set[int] = set()
    for element in root.iter():
        if element.tag == f"{OPEN_DOCUMENT_TABLE}table":
            yield f"[Table {element.get(f'{OPEN_DOCUMENT_TABLE}name', '')}]"
        elif element.tag == f"{OPEN_DOCUMENT_TABLE}table-row":
            cells = []
            for cell in element.iter(f"{OPEN_DOCUMENT_TABLE}table-cell"):
                cells.append("".join(cell.itertext()))
            for inner in element.iter():
                in_tables.add(id(inner))
            line = table_row(cells).strip(CELL_SEPARATOR)
            if line:
                yield line
        elif element.tag in (f"{OPEN_DOCUMENT_TEXT}p", f"{OPEN_DOCUMENT_TEXT}h") and id(element) not in in_tables:
            yield "".join(element.itertext())


ARCHIVE_READERS: dict[str, Callable[[bytes], Iterator[str]]] = {
    "word/document.xml": word_lines,
    "xl/workbook.xml": excel_lines,
    "ppt/presentation.xml": powerpoint_lines,
    "content.xml": open_document_lines,
}
"""The file that each kind of document's zip archive always holds, and the function that reads the document."""


def archive_text(content: bytes) -> str:
    """
    Return the text of an office document that is a zip archive.

    :param content: The file's bytes.
    :returns: The text.
    :raises AttachmentError: If it is another kind of archive, or can't be read.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            check_archive(archive)
            members = set(archive.namelist())
        for member, read_lines in ARCHIVE_READERS.items():
            if member in members:
                return joined(read_lines(content))
    except AttachmentError:
        raise
    except Exception as e:  # pylint: disable=broad-exception-caught
        # each of the packages raises errors of its own for a broken file.
        raise AttachmentError("The file can't be read. It may be damaged.") from e
    raise AttachmentError(f"This kind of file can't be read. {ACCEPTED_KINDS}")


def old_office_text(content: bytes) -> str:
    """
    Return the text of an Office file of the format before 2007, of which only Excel's can be read.

    An Office file of today's format that has a password looks the same from outside.

    :param content: The file's bytes.
    :returns: The text of an .xls workbook.
    :raises AttachmentError: If it is any other file.
    """
    try:
        text = joined(old_excel_lines(content))
    except Exception as e:  # pylint: disable=broad-exception-caught
        raise AttachmentError(
            "This file has a password, or is in an old Office format. Save it as .docx, .xlsx, .pptx or PDF without "
            "a password, then attach that."
        ) from e
    return text


__all__ = ["archive_text", "old_office_text"]
