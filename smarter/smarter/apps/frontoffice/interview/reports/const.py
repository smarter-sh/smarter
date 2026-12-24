"""
The constants of the Interview reports' CSV.

A person's answer is untrusted text, and a spreadsheet reads a cell that starts with ``=``, ``+``, ``-`` or ``@`` as a
formula: an answer such as ``=HYPERLINK(...)`` would run when the prompt engineer opens the file.
:data:`CSV_FORMULA_PREFIXES` lists those first characters, and
:func:`~smarter.apps.frontoffice.interview.reports.csv_export.csv_cell` puts an apostrophe before such a cell.

A step whose answer picks several options shows them in one cell, separated by :data:`CSV_PICK_SEPARATOR`.
"""

CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
"""The first characters with which a spreadsheet reads a cell as a formula.

A person's answer is untrusted text, and a spreadsheet that opens the CSV would run an answer such as
``=HYPERLINK(...)``. :func:`~smarter.apps.frontoffice.interview.reports.csv_export.csv_cell` puts an apostrophe before such a cell, which spreadsheets show as text.
"""


CSV_PICK_SEPARATOR = "; "
"""What separates the options that a person picked, in one cell of the CSV."""


__all__ = ["CSV_FORMULA_PREFIXES", "CSV_PICK_SEPARATOR"]
