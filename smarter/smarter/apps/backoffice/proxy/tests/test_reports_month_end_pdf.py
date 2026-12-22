"""Test the month-end usage report's PDF, :mod:`smarter.apps.backoffice.proxy.reports.month_end_pdf`."""

import io
from datetime import date

from pypdf import PdfReader

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import ProxyUsageUser
from smarter.apps.backoffice.proxy.reports.month_end import build_month_end_report
from smarter.apps.backoffice.proxy.reports.month_end_pdf import (
    MAX_ROWS,
    printable,
    render_pdf,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import MONTH_END_MONTH, MonthEndTestBase


def pdf_text(pdf: bytes) -> str:
    """The text of every page of a PDF."""
    reader = PdfReader(io.BytesIO(pdf))
    pages = [page.extract_text() for page in reader.pages]
    return "\n".join(pages)


class TestPrintable(SmarterTestBase):
    """Text as the PDF's built-in fonts print it."""

    def test_printable(self):
        self.assertEqual(printable("café"), "café")
        self.assertEqual(printable("用户 ann"), "?? ann")


class TestRenderPdf(MonthEndTestBase):
    """The PDF has the month's totals and a section per breakdown."""

    def test_the_whole_platform(self):
        pdf = render_pdf(build_month_end_report(MONTH_END_MONTH, None))
        self.assertTrue(pdf.startswith(b"%PDF-"))
        text = pdf_text(pdf)
        for expected in (
            "Proxy usage, March 2025",
            "All accounts",
            "Summary",
            "By Proxy",
            "test_month_end",
            "By day",
            "By account",
            "By user",
            self.other_user.username,
            "By Smarter API key",
            "No API key",
            "test_key",
            "By model",
            "gpt-6-sol",
            "Errors by HTTP status",
            "500",
            "$0.62",
            "Page 1 of",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertNotIn("By path", text)

    def test_one_account(self):
        """An account's own report has no section by account."""
        text = pdf_text(render_pdf(build_month_end_report(MONTH_END_MONTH, self.account)))
        self.assertIn(str(self.account.company_name), text)
        self.assertNotIn("By account", text)

    def test_a_month_without_requests(self):
        text = pdf_text(render_pdf(build_month_end_report(date(2025, 1, 1), None)))
        self.assertIn("No requests.", text)
        self.assertIn("No errors.", text)

    def test_a_long_table_is_cut(self):
        """At most MAX_ROWS rows of a breakdown, with a note that says how many there are."""
        report = build_month_end_report(MONTH_END_MONTH, None)
        users = []
        for number in range(MAX_ROWS + 5):
            users.append(
                ProxyUsageUser(user_profile_id=None, username=f"test_user_{number}", requests=1, errors=0, cost=0.0)
            )
        report.users = users
        text = pdf_text(render_pdf(report))
        self.assertIn(f"The {MAX_ROWS} costliest of {MAX_ROWS + 5}.", text)
        self.assertIn(f"test_user_{MAX_ROWS - 1}", text)
        self.assertNotIn(f"test_user_{MAX_ROWS + 4}", text)
