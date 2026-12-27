"""
The REST API of the Smarter Journal, with which a program reads the record of past requests.

An organization may have to copy its audit records to a system of its own, or search them with a script. The API is for
that. It only reads: every journal entry is written by the platform itself.

There is one version, :mod:`~smarter.apps.core.journal.api.v1`, under ``/api/v1/journal/``. People read the journal in
the Django admin instead (:mod:`smarter.apps.core.journal.admin`), and in the reports of the web console.
"""
