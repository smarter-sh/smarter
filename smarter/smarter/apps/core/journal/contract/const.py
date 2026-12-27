"""
The constants of the journal's API contract: where its JSON Schema is, and what a journal key looks like.

A client that receives a key in a response, and later asks for the entry, can check the key against
:data:`JOURNAL_KEY_PATTERN` first. The contract's models validate each key with it, and the API's OpenAPI document
publishes it.

:data:`SCHEMA_PATH` is the committed file that ``manage.py export_journal_contract_schema`` writes, and that a test
compares with the models. ``HERE`` is the folder that contains it.
"""

import os

HERE = os.path.abspath(os.path.dirname(__file__))
SCHEMA_PATH = os.path.join(HERE, "journal-contract.schema.json")
"""The JSON Schema of the contract, generated from :mod:`smarter.apps.core.journal.contract.models`."""

JOURNAL_KEY_PATTERN = r"^[a-f0-9]{64}$"
"""The format of a journal entry's key: 64 hexadecimal characters, from ``hash_factory(length=64)``."""
