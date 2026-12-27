"""
The JSON Schema of the journal's API contract, for client programs that aren't written in Python.

The contract is defined as Pydantic models, which only the platform can import. A JSON Schema describes the same JSON in
a form that any language can use. The Python, Node.js and Go SDKs keep a copy of ``journal-contract.schema.json``, and
their tests fail if their own types no longer agree with it.

**What it provides**

- :func:`journal_contract_schema` generates the schema, and :func:`journal_contract_schema_json` returns it as the text
  of the file.
- :func:`write_journal_contract_schema` writes the file. ``manage.py export_journal_contract_schema`` calls it.
- :data:`SCHEMA_ID` is the ``$id`` that identifies the schema.

A developer who changes :mod:`smarter.apps.core.journal.contract.models`, including a docstring, runs the command and
commits the file. Otherwise a test fails, because the docstrings and field descriptions are part of the schema.
"""

from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.typing import SmarterDictType

from .const import SCHEMA_PATH
from .models import CONTRACT_MODELS

SCHEMA_ID = smarter_schema_id("journal-contract.schema.json")


def journal_contract_schema() -> SmarterDictType:
    """
    Generate the JSON Schema of the contract, in the 2020-12 version of the standard.

    :returns: The schema. Its ``$defs`` has a definition for each of
        :data:`~smarter.apps.core.journal.contract.models.CONTRACT_MODELS`, and for the models that they use.
    """
    _, schema = models_json_schema(
        [(model, "validation") for model in CONTRACT_MODELS],
        title="Smarter Journal API contract",
        description=(
            "The envelope and error body of the Smarter api's journaled responses, and a journal entry. "
            "Generated from smarter.apps.core.journal.contract.models; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def journal_contract_schema_json() -> str:
    """
    Return the JSON Schema of the contract, as the text of ``journal-contract.schema.json``.

    The keys are sorted, so that the text changes only when the schema does.

    :returns: The schema, as indented JSON that ends with a newline.
    """
    return json.dumps(journal_contract_schema(), indent=2, sort_keys=True) + "\n"


def write_journal_contract_schema(path: str = SCHEMA_PATH) -> str:
    """
    Write the JSON Schema of the contract to a file, and replace the file if it exists.

    :param path: The file. The default is ``journal-contract.schema.json``, beside this module.
    :returns: The path of the file.
    """
    with open(path, "w", encoding="utf-8") as file:
        file.write(journal_contract_schema_json())
    return path


__all__ = ["SCHEMA_ID", "journal_contract_schema", "journal_contract_schema_json", "write_journal_contract_schema"]
