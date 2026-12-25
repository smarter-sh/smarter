"""Files of every kind that a person may attach, made with the programs' own packages, for the attachments' tests."""

import io
import zipfile
from email.message import EmailMessage

from docx import Document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

PDF_TEXT = "Quarterly results for the board"
"""What :func:`pdf_file` says."""


def image_file(image_format: str = "PNG", size: tuple[int, int] = (40, 20), mode: str = "RGB") -> bytes:
    """Return an image."""
    buffer = io.BytesIO()
    Image.new(mode, size, 120).save(buffer, image_format)
    return buffer.getvalue()


def pdf_file(text: str = PDF_TEXT) -> bytes:
    """Return a PDF of one page, with a line of text."""
    stream = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    content = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(content))
        content += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(content)
    content += b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets:
        content += b"%010d 00000 n \n" % offset
    content += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % start
    return content


def scanned_pdf_file(pages: int = 2) -> bytes:
    """Return a PDF whose pages are pictures."""
    images = [Image.new("RGB", (200, 300), (number, 90, 90)) for number in range(pages)]
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:])
    return buffer.getvalue()


def word_file() -> bytes:
    """Return a Word document with a paragraph, a table and another paragraph."""
    document = Document()
    document.add_paragraph("Before the table")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Course"
    table.rows[0].cells[1].text = "Price"
    document.add_paragraph("After the table")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def excel_file() -> bytes:
    """Return a workbook with two sheets."""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Prices"
    sheet.append(["Course", "Price"])
    sheet.append([])
    sheet.append(["Python, part 1", 300])
    workbook.create_sheet("Empty")
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def powerpoint_file() -> bytes:
    """Return a presentation with a slide that has a title, a table and speaker notes."""
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Our plan"  # type: ignore[union-attr]
    table = slide.shapes.add_table(1, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "Q1"
    table.cell(0, 1).text = "Q2"
    slide.notes_slide.notes_text_frame.text = "Pause here"  # type: ignore[union-attr]
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def archive_file(files: dict[str, str]) -> bytes:
    """Return a zip archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def open_document_file() -> bytes:
    """Return an OpenDocument file with a heading, a table and a paragraph."""
    xml = (
        '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
        "<text:h>Our policy</text:h>"
        '<table:table table:name="Fees"><table:table-row>'
        "<table:table-cell><text:p>Late</text:p></table:table-cell>"
        "<table:table-cell><text:p>10</text:p></table:table-cell>"
        "</table:table-row></table:table>"
        "<text:p>Refunds <text:span>within</text:span> a week</text:p>"
        "</office:document-content>"
    )
    return archive_file({"mimetype": "application/vnd.oasis.opendocument.text", "content.xml": xml})


def email_file(html: bool = False) -> bytes:
    """Return an email with an attachment."""
    message = EmailMessage()
    message["From"] = "ann@example.com"
    message["To"] = "bob@example.com"
    message["Subject"] = "The invoice"
    message["Date"] = "Mon, 01 Dec 2025 10:00:00 +0000"
    if html:
        message.set_content("<p>Hello <b>Bob</b></p>", subtype="html")
    else:
        message.set_content("Hello Bob")
    message.add_attachment(b"x", maintype="application", subtype="pdf", filename="invoice.pdf")
    return message.as_bytes()
