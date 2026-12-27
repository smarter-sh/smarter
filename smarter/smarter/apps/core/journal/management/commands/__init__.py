"""
The ``manage.py`` command of the Journal app, for a developer who has changed the journal's API contract.

:mod:`~smarter.apps.core.journal.management.commands.export_journal_contract_schema` writes the contract's JSON Schema,
a copy of which the SDKs test themselves against. A test fails until the new file is committed.

The journal has no command for operators. Celery Beat runs the deletion of old entries
(:mod:`smarter.apps.core.journal.retention`).
"""
