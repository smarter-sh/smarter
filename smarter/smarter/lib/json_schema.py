"""
The ids of the JSON Schemas that Smarter publishes.

The ``$id`` of a schema is the same on every platform, regardless of its domain and branding, because the web console
and the SDKs contain copies of the schemas.
"""

SMARTER_JSON_SCHEMA_BASE_URL = "https://smarter.sh/schemas"
"""The base url of the ``$id`` of each JSON Schema."""


def smarter_schema_id(filename: str) -> str:
    """
    Return the ``$id`` of a JSON Schema.

    .. code-block:: python

        smarter_schema_id("chat-contract.schema.json")
        # "https://smarter.sh/schemas/chat-contract.schema.json"

    :param filename: The file name of the schema.
    :returns: The ``$id``.
    """
    return f"{SMARTER_JSON_SCHEMA_BASE_URL}/{filename}"
