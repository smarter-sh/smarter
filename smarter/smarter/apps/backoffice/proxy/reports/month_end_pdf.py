"""
The month-end usage report as a PDF, the one attachment of its email.

:func:`render_pdf` lays out a :class:`~smarter.apps.backoffice.proxy.reports.month_end.MonthEndReport` on US Letter
pages with fpdf2: the month's totals, then one table per breakdown (by Proxy, day, account, user, Smarter API key and
model, and the errors by HTTP status), each under its own heading. The PDF's built-in fonts cover Latin-1 only, so other
characters, e.g. in a username, are printed as ``?``.
"""

from collections.abc import Sequence
from typing import Optional

from fpdf import FPDF, FontFace
from fpdf.enums import XPos, YPos

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    ProxyUsageTotals,
)
from smarter.common.conf import smarter_settings

from .month_end import (
    MonthEndReport,
    format_cost,
    format_count,
)

MAX_ROWS = 100
"""The most rows of one table, the costliest first.

Days are never cut: a month has at most 31.
"""

FONT = "Helvetica"
"""The report's font, one of the PDF's built-in ones."""

TITLE_SIZE = 18
"""The size of the report's title, in points."""

HEADING_SIZE = 13
"""The size of a table's heading, in points."""

TEXT_SIZE = 9
"""The size of the text and of the tables, in points."""

LINE_HEIGHT = 6
"""The height of a line, in millimeters."""

HEADINGS_STYLE = FontFace(emphasis="BOLD", fill_color=(230, 233, 238))
"""The style of a table's row of headings: bold, on a gray background."""

STRIPE_COLOR = (247, 248, 250)
"""The background of a table's alternate rows, as red, green and blue."""

MUTED_COLOR = (110, 115, 125)
"""The color of secondary text, as red, green and blue."""

TEXT_COLOR = (20, 20, 20)
"""The color of the text, as red, green and blue."""

METRIC_HEADINGS = ["Requests", "Errors", "Tokens", "Cost (USD)"]
"""The headings of the columns that every breakdown has, after its own."""

NO_API_KEY_LABEL = "No API key"
"""The row of the requests that were not sent with a Smarter API key."""

NO_MODEL_LABEL = "No model"
"""The row of the usage whose model the provider did not report."""


def printable(text: str) -> str:
    """
    Text that the PDF's built-in fonts can print: Latin-1, with ``?`` for any other character.

    :param text: Any text.
    :returns: The text, in Latin-1.
    """
    encoded = text.encode("latin-1", errors="replace")
    retval = encoded.decode("latin-1")
    return retval


def metric_cells(totals: ProxyUsageTotals) -> list[str]:
    """
    Return the cells of the columns that every breakdown has.

    :param totals: A row's totals.
    :returns: Its requests, errors, tokens and cost.
    """
    retval = [
        format_count(totals.requests),
        format_count(totals.errors),
        format_count(totals.total_tokens),
        format_cost(totals.cost),
    ]
    return retval


class MonthEndPdf(FPDF):
    """A US Letter PDF whose every page ends with the platform's name and the page's number."""

    def __init__(self, report: MonthEndReport):
        """
        Start the PDF of a report.

        :param report: The report.
        """
        super().__init__(orientation="portrait", unit="mm", format="Letter")
        self.report = report
        self.set_margins(left=15, top=15, right=15)
        self.set_auto_page_break(auto=True, margin=18)
        self.set_title(printable(report.title))
        self.set_creator(printable(smarter_settings.environment_platform_domain))
        self.set_creation_date(report.generated_at)

    def footer(self) -> None:
        """Print the platform's name and the page's number at the bottom of the page."""
        self.set_y(-14)
        self.set_font(FONT, size=8)
        self.set_text_color(*MUTED_COLOR)
        platform = printable(smarter_settings.environment_platform_domain)
        self.cell(0, 6, f"{platform}  |  {printable(self.report.title)}", align="L")
        self.set_x(self.l_margin)
        self.cell(0, 6, f"Page {self.page_no()} of {{nb}}", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(*TEXT_COLOR)

    def heading(self, text: str) -> None:
        """
        Start a section with its heading, on a new page if little room is left on this one.

        :param text: The heading.
        """
        room_needed = 40
        if self.get_y() + room_needed > self.page_break_trigger:
            self.add_page()
        self.ln(4)
        self.set_font(FONT, style="B", size=HEADING_SIZE)
        self.cell(0, 8, printable(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FONT, size=TEXT_SIZE)

    def note(self, text: str) -> None:
        """
        Write a line of muted text, e.g. under a table that was cut.

        :param text: The text.
        """
        self.set_font(FONT, style="I", size=TEXT_SIZE)
        self.set_text_color(*MUTED_COLOR)
        self.cell(0, LINE_HEIGHT, printable(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(*TEXT_COLOR)
        self.set_font(FONT, size=TEXT_SIZE)

    def grid(
        self,
        headings: Sequence[str],
        rows: Sequence[Sequence[str]],
        label_columns: int,
        label_width: float = 3,
    ) -> None:
        """
        Draw a table with striped rows: its label columns on the left, its numbers on the right.

        :param headings: The headings.
        :param rows: The rows' cells, as text.
        :param label_columns: How many of the first columns are labels, aligned left.
        :param label_width: The width of each label column, relative to a number column's.
        """
        widths: list[float] = []
        alignments: list[str] = []
        for index in range(len(headings)):
            if index < label_columns:
                widths.append(label_width)
                alignments.append("LEFT")
            else:
                widths.append(1.2)
                alignments.append("RIGHT")
        self.set_font(FONT, size=TEXT_SIZE)
        with self.table(
            col_widths=widths,
            text_align=alignments,
            headings_style=HEADINGS_STYLE,
            line_height=LINE_HEIGHT,
            cell_fill_color=STRIPE_COLOR,
            cell_fill_mode="ROWS",
            borders_layout="HORIZONTAL_LINES",
        ) as table:
            heading_row = table.row()
            for heading in headings:
                heading_row.cell(printable(heading))
            for cells in rows:
                row = table.row()
                for cell in cells:
                    row.cell(printable(cell))

    def breakdown(
        self,
        heading: str,
        label_headings: Sequence[str],
        rows: Sequence[tuple[Sequence[str], ProxyUsageTotals]],
        label_width: float = 3,
        limit: Optional[int] = MAX_ROWS,
    ) -> None:
        """
        Write a section of the report: a heading, then a table of each row's usage, at most ``limit`` rows.

        :param heading: The section's heading.
        :param label_headings: The headings of the label columns, e.g. ``["User"]``.
        :param rows: Each row's labels and totals.
        :param label_width: The width of each label column, relative to a number column's.
        :param limit: The most rows, or None for all of them.
        """
        self.heading(heading)
        if not rows:
            self.note("No requests.")
            return
        shown = rows
        if limit is not None:
            shown = rows[:limit]
        cells: list[list[str]] = []
        for labels, totals in shown:
            cells.append(list(labels) + metric_cells(totals))
        headings = list(label_headings) + METRIC_HEADINGS
        self.grid(headings, cells, label_columns=len(label_headings), label_width=label_width)
        if len(shown) < len(rows):
            self.note(f"The {len(shown)} costliest of {len(rows)}.")

    def summary(self) -> None:
        """Write the report's title, whose usage it is, and the month's totals."""
        report = self.report
        self.set_font(FONT, style="B", size=TITLE_SIZE)
        self.cell(0, 10, printable(report.title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FONT, size=TEXT_SIZE + 1)
        self.set_text_color(*MUTED_COLOR)
        period = f"{report.month:%B} 1 to {report.end.day}, {report.month:%Y}, UTC"
        self.cell(0, LINE_HEIGHT, printable(f"{report.account_name}  |  {period}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        generated = report.generated_at.strftime("%Y-%m-%d %H:%M UTC")
        platform = smarter_settings.environment_platform_domain
        self.cell(
            0, LINE_HEIGHT, printable(f"{platform}  |  generated {generated}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )
        self.set_text_color(*TEXT_COLOR)
        self.heading("Summary")
        totals = report.totals
        headings = ["Requests", "Errors", "Prompt tokens", "Completion tokens", "Total tokens", "Cost (USD)"]
        cells = [
            format_count(totals.requests),
            format_count(totals.errors),
            format_count(totals.prompt_tokens),
            format_count(totals.completion_tokens),
            format_count(totals.total_tokens),
            format_cost(totals.cost),
        ]
        self.grid(headings, [cells], label_columns=0)


Breakdown = list[tuple[Sequence[str], ProxyUsageTotals]]
"""The rows of a section: each row's labels and totals."""


def where_sections(pdf: MonthEndPdf, report: MonthEndReport) -> None:
    """
    Write the sections of where the requests went: by Proxy and by day.

    :param pdf: The PDF.
    :param report: The report.
    """
    proxies: Breakdown = []
    for proxy in report.proxies:
        proxies.append(([proxy.name, proxy.provider], proxy))
    pdf.breakdown("By Proxy", ["Proxy", "Provider"], proxies, label_width=2)

    days: Breakdown = []
    for day in report.days:
        days.append(([day.start.strftime("%a %d %b")], day))
    pdf.breakdown("By day", ["Day"], days, label_width=2, limit=None)


def who_sections(pdf: MonthEndPdf, report: MonthEndReport) -> None:
    """
    Write the sections of who sent the requests: by account (the whole platform's report only), user and API key.

    :param pdf: The PDF.
    :param report: The report.
    """
    if report.account_id is None:
        accounts: Breakdown = []
        for account in report.accounts:
            accounts.append(([account.name, account.account_number], account))
        pdf.breakdown("By account", ["Account", "Number"], accounts, label_width=2)

    users: Breakdown = []
    for user in report.users:
        users.append(([user.username], user))
    pdf.breakdown("By user", ["User"], users)

    api_keys: Breakdown = []
    for api_key in report.api_keys:
        name = api_key.name
        if api_key.key_id is None:
            name = NO_API_KEY_LABEL
        api_keys.append(([name], api_key))
    pdf.breakdown("By Smarter API key", ["API key"], api_keys)


def what_sections(pdf: MonthEndPdf, report: MonthEndReport) -> None:
    """
    Write the sections of what was asked: by model, and the errors by HTTP status.

    :param pdf: The PDF.
    :param report: The report.
    """
    models: Breakdown = []
    for llm_model in report.models:
        name = llm_model.model or NO_MODEL_LABEL
        models.append(([name], llm_model))
    pdf.breakdown("By model", ["Model"], models)

    pdf.heading("Errors by HTTP status")
    if not report.statuses:
        pdf.note("No errors.")
        return
    statuses: list[list[str]] = []
    for status in report.statuses:
        statuses.append([str(status.status), format_count(status.requests)])
    pdf.grid(["Status", "Requests"], statuses, label_columns=1, label_width=1)


def render_pdf(report: MonthEndReport) -> bytes:
    """
    Render the month-end report as a PDF.

    :param report: The report.
    :returns: The PDF's bytes.
    """
    pdf = MonthEndPdf(report)
    pdf.add_page()
    pdf.summary()
    where_sections(pdf, report)
    who_sections(pdf, report)
    what_sections(pdf, report)
    output = pdf.output()
    retval = bytes(output)
    return retval
