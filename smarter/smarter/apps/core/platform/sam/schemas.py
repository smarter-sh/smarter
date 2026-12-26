"""
The JSON Schema of a SAM kind's manifest, with a link to the kind's documentation.

The cli's ``json-schema`` command and the committed files of the api contract both get a kind's schema here, so that they
are the same.
"""

from typing import Union

from pydantic import BaseModel, JsonValue

from smarter.lib.typing import SmarterDictType

from .kinds import SAMKinds

EXTERNAL_DOCS_KEY = "externalDocs"
"""The key of the link to the documentation.

It is OpenAPI 3.1's own keyword for a schema, and a JSON Schema validator ignores it.
"""


def external_docs(kind: Union[str, SAMKinds]) -> dict[str, JsonValue]:
    """
    Return a kind's ``externalDocs``: the link to its page on docs.smarter.sh.

    The link comes from smarter-types, so that no client needs a list of the pages.

    .. code-block:: python

        external_docs("Secret")["url"]  # "https://docs.smarter.sh/smarter-resources/smarter-secret.html"

    :param kind: The kind, as a member or its value.
    :type kind: Union[str, SAMKinds]
    :returns: The link's ``description`` and ``url``.
    :rtype: dict[str, JsonValue]
    :raises ValueError: If ``kind`` is not a SAM kind.
    """
    member = SAMKinds(kind)
    return {"description": f"The documentation of {member.value}.", "url": member.docs_url}


def manifest_schema(kind: Union[str, SAMKinds], model: type[BaseModel]) -> SmarterDictType:
    """
    Return the JSON Schema (draft 2020-12) of a kind's manifest, with its ``externalDocs``.

    :param kind: The kind, as a member or its value.
    :type kind: Union[str, SAMKinds]
    :param model: The Pydantic model that the kind's broker validates manifests with.
    :type model: type[BaseModel]
    :returns: The schema.
    :rtype: SmarterDictType
    :raises ValueError: If ``kind`` is not a SAM kind.
    """
    schema = model.model_json_schema()
    schema[EXTERNAL_DOCS_KEY] = external_docs(kind)
    return schema


__all__ = ["EXTERNAL_DOCS_KEY", "external_docs", "manifest_schema"]
