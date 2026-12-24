"""
The cli's usage reports: the commands that the Smarter cli sent to the api, from their journal entries.

- :mod:`~smarter.apps.backoffice.api.reports.usage`: the usage report, its commands over time and its breakdowns;
- :mod:`~smarter.apps.backoffice.api.reports.history`: its history, the commands one by one.

Their contract and their web console api are :mod:`smarter.apps.backoffice.api.web.cli.reports`. They are read on demand; none
is part of a scheduled distribution.
"""
