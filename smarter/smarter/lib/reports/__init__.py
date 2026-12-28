"""
Components that all usage reports share.

- :mod:`smarter.lib.reports.periods`: the division of a date range into days, weeks, months or years.
- :mod:`smarter.lib.reports.contract`: the base model and types of the reports' api contracts.
- :mod:`smarter.lib.reports.remainder`: the usage that a breakdown can't attribute.
- :mod:`smarter.lib.reports.engine.contract`: the api contract of the common report engine.

The package is independent of the apps. The components that query the journal, charges and accounts are in
:mod:`smarter.apps.core.account.reports`.
"""
