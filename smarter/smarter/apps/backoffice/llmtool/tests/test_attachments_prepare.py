"""
Test how an attached file is prepared for the LLM: :mod:`smarter.apps.backoffice.llmtool.attachments.prepare`.

Each file is made with its program's own package: see :mod:`.attachment_files`.
"""

import io
from typing import Any
from unittest.mock import patch

from PIL import Image

from smarter.apps.backoffice.llmtool.attachments import (
    const,
    images,
    office,
    pdf,
    prepare,
    text,
)
from smarter.apps.backoffice.llmtool.attachments.exceptions import AttachmentError
from smarter.lib.unittest.base_classes import SmarterTestBase

from .attachment_files import (
    PDF_TEXT,
    archive_file,
    email_file,
    excel_file,
    image_file,
    open_document_file,
    pdf_file,
    powerpoint_file,
    scanned_pdf_file,
    word_file,
)


def heard(content: bytes, extension: str) -> str:
    """Stand in for the transcription model: say which format it got."""
    assert content
    return f"I am {extension}"


class TestPrepareFile(SmarterTestBase):
    """Test every kind of file that a person may attach."""

    def prepared(self, content: bytes, name: str = "file") -> prepare.PreparedFile:
        """Prepare a file."""
        return prepare.prepare_file(content, name, heard)

    def assertRefused(self, content: bytes, reason: str, name: str = "file") -> None:
        """The person is told why the file can't be read."""
        with self.assertRaises(AttachmentError) as context:
            self.prepared(content, name)
        self.assertIn(reason, str(context.exception))

    def test_images(self):
        """Every common format becomes a PNG or a JPEG."""
        for image_format in ("PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF", "HEIF", "AVIF"):
            with self.subTest(image_format=image_format):
                image = self.prepared(image_file(image_format, size=(64, 32))).image
                assert image is not None
                self.assertEqual((image.width, image.height), (64, 32))
                self.assertIn(image.extension, ("png", "jpg"))

    def test_a_large_image_is_shrunk(self):
        image = self.prepared(image_file(size=(4000, 1000))).image
        assert image is not None
        self.assertEqual((image.width, image.height), (const.MAX_IMAGE_SIDE, 500))

    def test_an_image_loses_its_location(self):
        """A photo's metadata, which can say where it was taken, isn't kept."""
        buffer = io.BytesIO()
        photo = Image.new("RGB", (40, 20))
        exif = photo.getexif()
        # 0x0112 is the orientation: 6 is a camera that was turned a quarter. 0x010E is the description.
        exif[0x0112] = 6
        exif[0x010E] = "at home"
        photo.save(buffer, "JPEG", exif=exif)
        image = self.prepared(buffer.getvalue()).image
        assert image is not None
        self.assertEqual((image.width, image.height), (20, 40))
        self.assertNotIn(b"at home", image.content)

    def test_refused_images(self):
        self.assertRefused(image_file()[:60], "")
        with patch.object(images, "MAX_IMAGE_PIXELS", 10):
            self.assertRefused(image_file(), "")

    def test_a_pdf_with_text(self):
        prepared = self.prepared(pdf_file())
        self.assertEqual(prepared.text, f"[Page 1]\n{PDF_TEXT}")

    def test_a_scanned_pdf(self):
        prepared = self.prepared(scanned_pdf_file(pages=3))
        self.assertEqual(prepared.text, "")
        self.assertEqual([(page.width, page.height) for page in prepared.pages], [(200, 300)] * 3)
        with patch.object(pdf, "MAX_SCANNED_PAGES", 2):
            self.assertEqual(len(self.prepared(scanned_pdf_file(pages=3)).pages), 2)

    def test_refused_pdfs(self):
        self.assertRefused(b"%PDF-1.4 and nothing else", "PDF")
        self.assertRefused(pdf_file(text=""), "no text")

    def test_office_documents(self):
        """The text of each kind, in the document's order."""
        cases = (
            (word_file(), "Before the table\nCourse | Price\nAfter the table"),
            (excel_file(), '[Sheet Prices]\nCourse,Price\n"Python, part 1",300\n[Sheet Empty]'),
            (powerpoint_file(), "[Slide 1]\nOur plan\nQ1 | Q2\n[Notes of slide 1]\nPause here"),
            (open_document_file(), "Our policy\n[Table Fees]\nLate | 10\nRefunds within a week"),
        )
        for content, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(self.prepared(content).text, expected)

    def test_refused_archives(self):
        self.assertRefused(archive_file({"readme.txt": "hi"}), "can't be read")
        self.assertRefused(archive_file({"word/document.xml": "not XML"}), "damaged")
        self.assertRefused(b"PK\x03\x04 cut off", "damaged")
        with patch.object(office, "MAX_UNZIPPED_BYTES", 10):
            self.assertRefused(word_file(), "too large")

    def test_old_office_files(self):
        """Only an .xls workbook is read; any other gets advice."""
        self.assertRefused(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600, "Save it as .docx")

    def test_old_excel_values(self):
        """An .xls cell's date is a date, and a whole number has no fraction."""
        cell: Any = office.xlrd.sheet.Cell
        self.assertEqual(str(office.old_excel_value(cell(office.xlrd.XL_CELL_DATE, 45000.0), 0)), "2023-03-15 00:00:00")
        self.assertEqual(office.old_excel_value(cell(office.xlrd.XL_CELL_DATE, 1e12), 0), 1e12)
        self.assertEqual(office.old_excel_value(cell(office.xlrd.XL_CELL_NUMBER, 12.0), 0), 12)
        self.assertEqual(office.old_excel_value(cell(office.xlrd.XL_CELL_TEXT, "a"), 0), "a")

    def test_text_files(self):
        """Anything that is text is read as it is, whatever its name."""
        for name, content in (
            ("data.csv", "id,name\n1,Zoë"),
            ("app.py", "def main():\n    return 1"),
            ("page.js", "export const a = 1;"),
            ("config.yaml", "a: 1\nb:\n  - 2"),
            ("no_extension", "just notes"),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.prepared(content.encode("utf-8"), name).text, content)

    def test_text_encodings(self):
        """Files that Windows programs saved are read too."""
        for encoding in ("utf-8-sig", "utf-16", "cp1252"):
            with self.subTest(encoding=encoding):
                self.assertEqual(self.prepared("Café".encode(encoding)).text, "Café")

    def test_rich_text(self):
        self.assertEqual(self.prepared(rb"{\rtf1\ansi Hello {\b world}.\par Bye}").text, "Hello world.\nBye")

    def test_emails(self):
        for html in (False, True):
            with self.subTest(html=html):
                said = self.prepared(email_file(html)).text
                self.assertIn("From: ann@example.com", said)
                self.assertIn("Subject: The invoice", said)
                self.assertIn("Attachment, not included: invoice.pdf", said)
                self.assertIn("Hello", said)
                self.assertNotIn("<b>", said)

    def test_a_long_sql_dump_keeps_its_tables(self):
        """The definition of the last table is read, though megabytes of rows come before it."""
        rows = "\n".join(
            f"INSERT INTO `courses` VALUES ({number},'{'x' * 80}');" for number in range(2000)  # nosec B608
        )  # nosec B608
        copied = "\n".join(f"{number}\tAnn" for number in range(500))
        dump = (
            f"CREATE TABLE `courses` (id INT);\n{rows}\n"
            f"CREATE TABLE people (id INT);\nCOPY public.people (id, name) FROM stdin;\n{copied}\n\\.\n"
            "CREATE VIEW enrolled AS SELECT 1;"
        )
        said = self.prepared(dump.encode(), "dump.sql").text
        self.assertLess(len(said), 3000)
        for part in ("CREATE TABLE `courses`", "CREATE TABLE people", "CREATE VIEW enrolled", "VALUES (0,"):
            self.assertIn(part, said)
        self.assertIn("left out the other rows of `courses`", said)
        self.assertIn("left out the other rows of public.people", said)
        # a short script is read whole.
        script = "INSERT INTO a VALUES (1);\n" * 10  # nosec B608
        self.assertEqual(self.prepared(script.encode(), "seed.sql").text, script.strip())

    def test_a_long_text_is_cut(self):
        with patch.object(text, "MAX_DOCUMENT_CHARACTERS", 20):
            said = self.prepared(b"one line\n" * 10).text
        self.assertTrue(said.endswith(text.TRUNCATED_TEXT))

    def test_recordings(self):
        """Each format is transcribed, as the format that it is."""
        for content, extension in (
            (b"ID3\x04 music", "mp3"),
            (b"\xff\xfb\x90\x00", "mp3"),
            (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"),
            (b"OggS\x00", "ogg"),
            (b"fLaC\x00", "flac"),
            (b"\x1aE\xdf\xa3 webm", "webm"),
            (b"\x00\x00\x00\x20ftypM4A \x00", "m4a"),
            (b"\x00\x00\x00\x20ftypisom\x00", "mp4"),
        ):
            with self.subTest(extension=extension):
                said = self.prepared(content).text
                self.assertEqual(said, f"[What is said in the recording]\nI am {extension}")

    def test_refused_files(self):
        """What can't be read says what can."""
        self.assertRefused(b"\xff\xf1\x50\x80", "Save it as MP3")
        self.assertRefused(b"FORM\x00\x00\x00\x00AIFF", "Save it as MP3")
        self.assertRefused(b"\x7fELF\x00\x01", "Attach an image")
        self.assertRefused(b"   \n", "no text")
        with patch.object(prepare, "MAX_RECORDING_BYTES", 3):
            self.assertRefused(b"OggS\x00", "larger than 25 MB")
        with self.assertRaisesRegex(AttachmentError, "Nothing is said"):
            prepare.prepare_file(b"OggS\x00", "a.ogg", lambda content, extension: " ")

    def test_text_that_looks_like_a_signature(self):
        """A text that begins as another kind of file does is still a text."""
        self.assertEqual(self.prepared(b"FORMAT of the report").text, "FORMAT of the report")
