"""
Extract the text of attached office documents.

- **Word** (.docx): paragraphs and tables, in document order.
- **Excel** (.xlsx, .xls): each sheet as comma-separated rows, with the most recently calculated values of its formulas.
- **PowerPoint** (.pptx): the text, tables and speaker notes of each slide.
- **OpenDocument** (.odt, .ods, .odp), the format of LibreOffice, to which Google Docs can also export: paragraphs and
  table rows.

All of these formats except .xls are zip archives of XML files. The type of a document is determined by the files that
its archive contains (:data:`ARCHIVE_READERS`).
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
"""The separator between the cells of a table row."""

OPEN_DOCUMENT_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
"""The XML namespace of OpenDocument text elements, in the notation that ElementTree prefixes to a tag's name."""

OPEN_DOCUMENT_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
"""The XML namespace of OpenDocument table elements, in the same notation."""


def check_archive(archive: zipfile.ZipFile) -> None:
    """
    Reject a zip archive whose uncompressed size would exhaust the worker's memory.

    This protects against zip bombs: small archives that expand to gigabytes of data.

    :param archive: The archive.
    :raises AttachmentError: If the uncompressed size exceeds :data:`~.const.MAX_UNZIPPED_BYTES`.
    """
    unzipped = 0
    for member in archive.infolist():
        unzipped += member.file_size
    if unzipped > MAX_UNZIPPED_BYTES:
        raise AttachmentError("The file is too large once it is unpacked.")


def table_row(cells: list[str]) -> str:
    """
    Format a table row as a single line of text.

    :param cells: The text of each cell.
    :returns: The cells, separated by :data:`CELL_SEPARATOR`, with line breaks replaced by spaces.
    """
    flat = [cell.replace("\n", " ").strip() for cell in cells]
    return CELL_SEPARATOR.join(flat)


def csv_line(values: list[object]) -> str:
    """
    Format a spreadsheet row as comma-separated text.

    :param values: The values of the row's cells.
    :returns: The line, without trailing empty cells.
    """
    cells = ["" if value is None else str(value) for value in values]
    while cells and not cells[-1]:
        cells.pop()
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(cells)
    return buffer.getvalue()


def word_lines(content: bytes) -> Iterator[str]:
    """
    Yield the text of a Word document, line by line.

    :param content: The file's contents.
    :yields: The paragraphs and table rows, in document order.
    """
    # pylint: disable=C0415
    # imported lazily, because the package is slow to import, and few processes ever need it.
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
    Yield the text of an Excel workbook, line by line.

    :param content: The file's contents.
    :yields: The name of each sheet, followed by its non-empty rows.
    """
    # pylint: disable=C0415
    # imported lazily, because the package is slow to import, and few processes ever need it.
    from openpyxl import load_workbook

    # data_only returns each formula's most recently calculated value, rather than the formula itself.
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    for sheet in workbook.worksheets:
        yield f"[Sheet {sheet.title}]"
        for row in sheet.iter_rows(values_only=True):
            line = csv_line(list(row))
            if line:
                yield line


def old_excel_value(cell: xlrd.sheet.Cell, date_mode: int) -> object:
    """
    Return the value of a cell in an .xls workbook, converting dates and whole numbers from their stored form.

    The format stores a date as a serial number of days, and every number as a float.

    :param cell: The cell.
    :param date_mode: The workbook's date system: 0 if serial numbers count from 1900, or 1 if they count from 1904.
    :returns: The value. A serial number that is not a valid date is returned unconverted.
    """
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate_as_datetime(float(cell.value), 1 if date_mode else 0)
        except (ValueError, OverflowError):
            return cell.value
    if cell.ctype == xlrd.XL_CELL_NUMBER and cell.value == int(cell.value):
        # the format stores every number as a float, e.g. 12.0.
        return int(cell.value)
    return cell.value


def old_excel_lines(content: bytes) -> Iterator[str]:
    """
    Yield the text of an .xls workbook, the format that preceded Excel 2007, line by line.

    :param content: The file's contents.
    :yields: The name of each sheet, followed by its non-empty rows.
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
    Yield the text of a shape on a slide, line by line.

    :param shape: The shape: a text box, a table, a group of shapes, or any other type.
    :yields: The lines of the shape's text and the rows of its table, including those of any nested shapes.
    """
    # only a group shape has nested shapes.
    for inner in getattr(shape, "shapes", []):
        yield from shape_lines(inner)
    if shape.has_text_frame:
        yield from shape.text_frame.text.splitlines()  # type: ignore[attr-defined]
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:  # type: ignore[attr-defined]
            yield table_row([cell.text for cell in row.cells])


def powerpoint_lines(content: bytes) -> Iterator[str]:
    """
    Yield the text of a PowerPoint presentation, line by line.

    :param content: The file's contents.
    :yields: The number of each slide, followed by its text, tables and speaker notes.
    """
    # pylint: disable=C0415
    # imported lazily, because the package is slow to import, and few processes ever need it.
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
    Yield the text of an OpenDocument text document, spreadsheet or presentation, line by line.

    :param content: The file's contents.
    :yields: The headings, paragraphs and table rows, in document order.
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
"""The text extractor for each type of document, keyed by the archive member that identifies the type."""


def archive_text(content: bytes) -> str:
    """
    Return the text of an office document that is a zip archive.

    :param content: The file's contents.
    :returns: The text.
    :raises AttachmentError: If the archive is not a supported document, is too large, or cannot be read.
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
        # each of the parsing packages raises its own exceptions for a malformed file.
        raise AttachmentError("The file can't be read. It may be damaged.") from e
    raise AttachmentError(f"This kind of file can't be read. {ACCEPTED_KINDS}")


def old_office_text(content: bytes) -> str:
    """
    Return the text of a file in the binary Office format that preceded Office 2007.

    Only Excel workbooks can be read. A password-protected file in a current Office format has the same file signature,
    so it is also handled here, and rejected.

    :param content: The file's contents.
    :returns: The text of the .xls workbook.
    :raises AttachmentError: If the file is not a readable .xls workbook.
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
