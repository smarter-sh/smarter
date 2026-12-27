"""
Reports about API keys: what they are used for, and which of them need attention.

An API key gives a program access to Smarter until someone turns it off. Two questions about it recur, and each has a
module:

- :mod:`~smarter.apps.core.drf.reports.usage`: what does this program do with Smarter, and what does it cost? The module
  declares to the report engine what counts as the usage of a key.
- :mod:`~smarter.apps.core.drf.reports.credentials`: which credentials have expired, or are no longer used? The module
  builds a report on API keys and Secrets together.

The web console displays both. The endpoints of the first are in :mod:`smarter.apps.core.drf.api.web.reports`, and that
of the second is in :mod:`smarter.apps.backoffice.console.api.web.reports.views`.
"""
