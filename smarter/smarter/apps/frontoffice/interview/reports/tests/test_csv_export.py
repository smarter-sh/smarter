"""Test an Interview's runs as a CSV file: :mod:`smarter.apps.frontoffice.interview.reports.csv_export`."""

import csv
import io
from datetime import date

from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewReportQuery,
    InterviewRunAnswer,
)
from smarter.apps.frontoffice.interview.reports import (
    answer_cell,
    csv_cell,
    csv_filename,
    runs_csv,
)
from smarter.apps.frontoffice.interview.reports.tests.helpers import (
    InterviewReportsTestBase,
)


class TestCsvExport(InterviewReportsTestBase):
    """Test the CSV's rows and columns, its cells, and its file name."""

    def test_csv(self):
        """The CSV has one row per run, oldest first, and one column per step."""
        rows = list(csv.reader(io.StringIO(runs_csv(self.owner_profile, self.interview, InterviewReportQuery()))))
        header = rows[0]
        self.assertEqual(header[0], "run")
        self.assertEqual(header[-2:], ["pizzas", "address"])
        self.assertEqual(
            [row[0] for row in rows[1:]], [str(self.finished.pk), str(self.other_finished.pk), str(self.in_progress.pk)]
        )
        self.assertEqual(rows[1][-2:], ["Margherita", "Ada"])
        # the answer that a spreadsheet would run as a formula is text.
        self.assertEqual(rows[2][-1], "'=HYPERLINK(1)")

    def test_typed_values(self):
        """A field's typed value fills its cell, in place of the person's words."""
        row = InterviewRunAnswer(
            step="address", question="Where?", other="100 main st, vancouver", value="100 Main St, Vancouver, BC, CA"
        )
        self.assertEqual(answer_cell(row), "100 Main St, Vancouver, BC, CA")
        self.assertEqual(answer_cell(InterviewRunAnswer(step="name", question="Who?", other="Ada")), "Ada")
        picked = InterviewRunAnswer(step="size", question="Which size?", picks=["Large", "Thin"], other="extra hot")
        self.assertEqual(answer_cell(picked), "Large; Thin; extra hot")

    def test_csv_cell(self):
        """A cell that starts as a formula does is escaped, and None is empty."""
        self.assertEqual(csv_cell(None), "")
        self.assertEqual(csv_cell(3), "3")
        self.assertEqual(csv_cell("+1 555"), "'+1 555")
        self.assertEqual(csv_cell("@SUM(A1)"), "'@SUM(A1)")

    def test_csv_filename(self):
        """The file is named after the Interview and the day."""
        self.assertEqual(csv_filename(self.interview, date(2026, 12, 20)), f"{self.interview.name}-runs-2026-12-20.csv")
