"""
The JSON Schema of a kind of manifest, with a link to the documentation of the kind.

A person who writes a manifest makes mistakes in the names of its fields. With the schema, an editor such as VS Code can
complete the names and mark an error while the person types, and a link leads to the page that explains the kind. A
program can check a manifest with it before it sends it.

- :func:`manifest_schema` returns the schema. The CLI's ``json-schema`` command returns it to a user, and the published
  files of the API's contract contain it. Both call this function, so they are the same.
- :func:`external_docs` returns the link, which the OpenAPI document contains as well.

A schema is generated from the Pydantic model with which the kind's broker validates manifests, so the two can't
disagree.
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
